"""Segmentation endpoints.

/segment/interactive — sync point/box on one image, with the mask-refinement
loop: `prior_annotation_id` reloads that annotation's stored low-res logits
and feeds them back to SAM-3 as a mask prompt alongside the new clicks.

/segment/concept — sync text prompt → all matching instances (PCS head).
Text-only: samgeo's SamGeo3 wrapper exposes no exemplar parameter and no
lower-level exemplar API has been confirmed in vendor/sam3 (APPENDIX.md), so
a populated `exemplars` field gets an explicit 501 rather than being
silently dropped.

/segment/tiled — async job; returns a poll URL immediately, never ties a
full-scene sweep to an HTTP timeout.

Every model proposal is persisted as an annotation (status='proposed') the
moment it's produced — the annotations table is the future training set.
"""

from __future__ import annotations

import asyncio
import uuid

from fastapi import APIRouter, HTTPException, Request

from ..repository import AnnotationRecord, JobRecord, as_multipolygon
from ..schemas import (
    ConceptInstance,
    ConceptSegmentRequest,
    ConceptSegmentResponse,
    InteractiveSegmentRequest,
    InteractiveSegmentResponse,
    JobCreatedResponse,
    JobStatusResponse,
    PolygonFeature,
    TiledSegmentRequest,
)

router = APIRouter(prefix="/segment", tags=["segment"])


def _require_loaded(request: Request) -> None:
    if not request.app.state.backend.loaded:
        raise HTTPException(status_code=503, detail="model still loading; poll /healthz")


async def _get_image_or_404(request: Request, image_id: uuid.UUID):
    image = await request.app.state.repo.get_image(image_id)
    if image is None:
        raise HTTPException(status_code=404, detail="image not found")
    return image


def _coord_space_of(image) -> str:
    return "crs" if image.crs else "pixel"


def _feature(geometry: dict, image, score: float | None, **props) -> PolygonFeature:
    return PolygonFeature(
        geometry=geometry,
        properties={
            "score": score,
            # honest coordinate-space flag: "crs" (see `crs` property) or "pixel"
            "coord_space": _coord_space_of(image),
            "crs": image.crs,
            **props,
        },
    )


@router.post("/interactive", response_model=InteractiveSegmentResponse)
async def segment_interactive(
    body: InteractiveSegmentRequest, request: Request
) -> InteractiveSegmentResponse:
    _require_loaded(request)
    state = request.app.state
    image = await _get_image_or_404(request, body.image_id)

    if body.coord_space == "lonlat" and not image.crs:
        raise HTTPException(
            status_code=422,
            detail="image is not georeferenced (crs is null); lonlat prompts are "
            "meaningless here — use pixel coordinates",
        )

    mask_input = None
    if body.prior_annotation_id is not None:
        prior = await state.repo.get_annotation(body.prior_annotation_id)
        if prior is None:
            raise HTTPException(status_code=404, detail="prior annotation not found")
        if prior.image_id != image.image_id:
            raise HTTPException(
                status_code=422, detail="prior annotation belongs to a different image"
            )
        if not prior.logits_uri:
            raise HTTPException(
                status_code=422,
                detail="prior annotation has no stored logits to refine from",
            )
        import numpy as np

        mask_input = await asyncio.to_thread(np.load, prior.logits_uri)

    settings = state.settings
    # Single ambiguous click benefits from multimask; refinements and
    # multi-prompt requests are unambiguous (per SAM's own guidance).
    multimask = (
        bool(settings.interactive.get("multimask_output", True))
        and mask_input is None
        and body.box is None
        and len(body.points) <= 1
    )

    async with state.gpu_lock:
        try:
            result = await asyncio.to_thread(
                state.backend.predict_interactive,
                image,
                [(p.x, p.y) for p in body.points] or None,
                [p.label for p in body.points] or None,
                body.box,
                mask_input,
                body.coord_space,
                multimask,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc))

    annotation_id = uuid.uuid4()
    logits_uri = None
    if result.logits is not None:
        import numpy as np

        logits_path = settings.logits_dir() / f"{annotation_id}.npy"
        await asyncio.to_thread(np.save, logits_path, result.logits)
        logits_uri = str(logits_path)

    prompt = {
        "type": "point" if body.points else "box",
        "points": [p.model_dump() for p in body.points],
        "box": body.box,
        "coord_space": body.coord_space,
        "prior_annotation_id": (
            str(body.prior_annotation_id) if body.prior_annotation_id else None
        ),
        "backend": settings.model["backend"],
        "model": settings.model["model_id"],
    }
    record = AnnotationRecord(
        annotation_id=annotation_id,
        image_id=image.image_id,
        geometry=as_multipolygon(result.geometry),
        label=body.label,
        source="model",
        prompt=prompt,
        score=result.score,
        logits_uri=logits_uri,
    )
    await state.repo.add_annotation(record)

    return InteractiveSegmentResponse(
        annotation_id=annotation_id,
        polygon=_feature(record.geometry, image, result.score, label=body.label),
    )


@router.post("/concept", response_model=ConceptSegmentResponse)
async def segment_concept(
    body: ConceptSegmentRequest, request: Request
) -> ConceptSegmentResponse:
    if body.exemplars:
        # Deliberate hard error, not a silent drop: the request schema keeps the
        # field so clients don't have to change when exemplar support lands.
        raise HTTPException(
            status_code=501,
            detail="visual-exemplar prompting is not yet supported: samgeo's "
            "SamGeo3 wrapper only accepts a text prompt, and no lower-level "
            "exemplar API has been confirmed in the vendored sam3 repo. "
            "Retry with `text` only.",
        )
    _require_loaded(request)
    state = request.app.state
    image = await _get_image_or_404(request, body.image_id)

    async with state.gpu_lock:
        results = await asyncio.to_thread(state.backend.predict_concept, image, body.text)

    label = body.text
    instances: list[ConceptInstance] = []
    for result in results:
        record = AnnotationRecord(
            annotation_id=uuid.uuid4(),
            image_id=image.image_id,
            geometry=as_multipolygon(result.geometry),
            label=label,
            source="model",
            prompt={
                "type": "text",
                "value": body.text,
                "backend": state.settings.model["backend"],
                "model": state.settings.model["model_id"],
            },
            score=result.score,
        )
        await state.repo.add_annotation(record)
        instances.append(
            ConceptInstance(
                annotation_id=record.annotation_id,
                polygon=_feature(record.geometry, image, result.score, label=label),
                label=label,
                score=result.score,
            )
        )
    return ConceptSegmentResponse(instances=instances)


@router.post("/tiled", response_model=JobCreatedResponse, status_code=202)
async def segment_tiled(body: TiledSegmentRequest, request: Request) -> JobCreatedResponse:
    _require_loaded(request)
    state = request.app.state
    image = await _get_image_or_404(request, body.image_id)

    tiling = state.settings.tiling
    job = JobRecord(
        job_id=uuid.uuid4(),
        kind="tiled_segmentation",
        image_id=image.image_id,
        params={
            "text": body.text,
            "tile_size": body.tile_size or tiling["tile_size"],
            "overlap": body.overlap if body.overlap is not None else tiling["overlap"],
        },
    )
    await state.repo.create_job(job)
    state.job_runner.schedule_tiled(job.job_id)
    return JobCreatedResponse(
        job_id=job.job_id, status=job.status, poll=f"/segment/jobs/{job.job_id}"
    )


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
async def get_job(job_id: uuid.UUID, request: Request) -> JobStatusResponse:
    job = await request.app.state.repo.get_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return JobStatusResponse(
        job_id=job.job_id,
        kind=job.kind,
        status=job.status,
        result=job.result,
        error=job.error,
    )
