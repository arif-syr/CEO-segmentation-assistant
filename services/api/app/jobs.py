"""Async job runner for long-running segmentation work.

/segment/tiled must never be tied to an HTTP request's timeout: the route
persists a job row, schedules `run_tiled_job` on the event loop, and returns
a poll URL immediately. Model work runs in a worker thread (the backend is
synchronous); a per-app asyncio.Lock serializes GPU access with the
interactive endpoints.

Jobs are persisted in the `jobs` table, so poll URLs stay valid across API
restarts — a job that was `running` when the process died just stays
`running`/orphaned and can be re-queued by the operator; heavier recovery is
deliberately out of scope for a local-first single-GPU service.
"""

from __future__ import annotations

import asyncio
import logging
import uuid

from .backends.base import Backend
from .repository import Repository

logger = logging.getLogger(__name__)


class JobRunner:
    def __init__(self, repo: Repository, backend: Backend, gpu_lock: asyncio.Lock, settings):
        self._repo = repo
        self._backend = backend
        self._gpu_lock = gpu_lock
        self._settings = settings
        self._tasks: set[asyncio.Task] = set()

    def schedule_tiled(self, job_id: uuid.UUID) -> None:
        task = asyncio.get_running_loop().create_task(self._run_tiled(job_id))
        # keep a strong reference so the task isn't garbage-collected mid-run
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _run_tiled(self, job_id: uuid.UUID) -> None:
        job = await self._repo.get_job(job_id)
        if job is None:
            logger.error("job %s vanished before it could run", job_id)
            return
        await self._repo.update_job(job_id, {"status": "running"})
        try:
            image = await self._repo.get_image(job.image_id)
            if image is None:
                raise ValueError(f"image {job.image_id} no longer exists")
            params = job.params
            output_dir = str(self._settings.outputs_dir() / str(job_id))
            async with self._gpu_lock:
                result = await asyncio.to_thread(
                    self._backend.run_tiled,
                    image,
                    params["text"],
                    params["tile_size"],
                    params["overlap"],
                    output_dir,
                )
            await self._repo.update_job(job_id, {"status": "succeeded", "result": result})
        except Exception as exc:  # a failed sweep must never take the app down
            logger.exception("tiled job %s failed", job_id)
            await self._repo.update_job(job_id, {"status": "failed", "error": str(exc)})

    async def drain(self) -> None:
        """Wait for in-flight jobs (used by tests and clean shutdown)."""
        if self._tasks:
            await asyncio.gather(*list(self._tasks), return_exceptions=True)
