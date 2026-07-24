"""TrainingBackend — pluggable fine-tune compute (to-be-decided.md §B).

`submit(job_config) -> job_id` / `poll(job_id) -> JobStatus`, nothing more.

* LocalBackend: subprocess on this box's GPU, fully implemented (but never
  executed in the authoring session — see README).
* SlurmBackend: interface stub. The command construction is real — the
  vendored train.py already does SLURM submission itself via submitit
  (`--use-cluster 1 --partition ... --account ... --qos ...`), so the backend
  is just ssh + that command — but submit() raises until to-be-decided.md §B
  (cluster host, partition, shared-filesystem story) is answered.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class TrainingJobConfig:
    run_id: str
    config_name: str            # e.g. "configs/segmentation_service/<run_id>.yaml"
    vendor_sam3_dir: Path
    experiment_log_dir: Path
    num_gpus: int = 1
    num_nodes: int = 1
    env: dict[str, str] = field(default_factory=dict)  # e.g. HF_TOKEN


@dataclass
class JobStatus:
    job_id: str
    status: str                 # queued | running | succeeded | failed
    metrics: dict[str, Any] = field(default_factory=dict)


class TrainingBackend(ABC):
    @abstractmethod
    def submit(self, job_config: TrainingJobConfig) -> str: ...

    @abstractmethod
    def poll(self, job_id: str) -> JobStatus: ...


class LocalBackend(TrainingBackend):
    """Runs the vendored train.py as a detached subprocess on the local box.

    Bookkeeping lives on disk (runs_dir/<job_id>/) rather than in this
    process, so poll() works from any process later — including after the CLI
    that submitted the job has exited. The subprocess is wrapped in a tiny
    shell line that records the exit code to a file for the same reason.
    """

    def __init__(self, runs_dir: str | Path):
        self._runs_dir = Path(runs_dir)

    def build_command(self, job_config: TrainingJobConfig) -> list[str]:
        return [
            sys.executable,
            str(job_config.vendor_sam3_dir / "sam3" / "train" / "train.py"),
            "-c",
            job_config.config_name,
            "--use-cluster",
            "0",
            "--num-gpus",
            str(job_config.num_gpus),
        ]

    def submit(self, job_config: TrainingJobConfig) -> str:
        job_dir = self._runs_dir / job_config.run_id
        job_dir.mkdir(parents=True, exist_ok=True)
        command = self.build_command(job_config)

        env = dict(os.environ)
        env.update(job_config.env)
        # Make both the vendored package tree and our finetune package (the
        # Hydra _target_ finetune.lora.build_sam3_lora_image_model) importable
        # inside the trainer, on top of whatever is already set.
        extra_path = str(job_config.vendor_sam3_dir)
        env["PYTHONPATH"] = (
            f"{extra_path}:{env['PYTHONPATH']}" if env.get("PYTHONPATH") else extra_path
        )

        log_path = job_dir / "train.log"
        exit_code_path = job_dir / "exit_code"
        # `exec`-less wrapper so the exit code lands in a file poll() can read
        # long after this process is gone.
        shell_line = (
            f"{shlex.join(command)}; echo $? > {shlex.quote(str(exit_code_path))}"
        )
        with open(log_path, "ab") as log_file:
            process = subprocess.Popen(
                ["bash", "-c", shell_line],
                cwd=str(job_config.vendor_sam3_dir),
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,  # survives the submitting CLI exiting
            )
        meta = {
            "run_id": job_config.run_id,
            "pid": process.pid,
            "command": command,
            "experiment_log_dir": str(job_config.experiment_log_dir),
        }
        with open(job_dir / "job.json", "w") as f:
            json.dump(meta, f, indent=2)
        return job_config.run_id

    def poll(self, job_id: str) -> JobStatus:
        job_dir = self._runs_dir / job_id
        meta_path = job_dir / "job.json"
        if not meta_path.is_file():
            raise KeyError(f"unknown local training job: {job_id}")
        with open(meta_path) as f:
            meta = json.load(f)

        exit_code_path = job_dir / "exit_code"
        if exit_code_path.is_file():
            exit_code = int(exit_code_path.read_text().strip() or "1")
            status = "succeeded" if exit_code == 0 else "failed"
        elif _pid_alive(meta["pid"]):
            status = "running"
        else:
            # process gone without writing an exit code — killed hard
            status = "failed"

        metrics: dict[str, Any] = {}
        try:
            from .tb_metrics import read_latest_scalars

            metrics = read_latest_scalars(
                Path(meta["experiment_log_dir"]) / "tensorboard"
            )
        except Exception:
            # metrics are best-effort; absence of event files (or of
            # tensorboard itself) must not break polling
            pass
        return JobStatus(job_id=job_id, status=status, metrics=metrics)


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):
        return False
    return True


class SlurmBackend(TrainingBackend):
    """SSH + the vendored trainer's own SLURM submission (submitit).

    STUB — blocked on to-be-decided.md §B: cluster host, partition/account/
    qos, whether a shared filesystem is visible to both sides (for the
    dataset and checkpoints) and whether HF_TOKEN is provisioned on compute
    nodes. `build_remote_command()` is the real command shape, kept
    implemented and unit-tested so answering §B is a wiring exercise, not a
    design one.
    """

    def __init__(
        self,
        ssh_host: str,
        remote_sam3_dir: str,
        partition: str | None = None,
        account: str | None = None,
        qos: str | None = None,
    ):
        self.ssh_host = ssh_host
        self.remote_sam3_dir = remote_sam3_dir
        self.partition = partition
        self.account = account
        self.qos = qos

    def build_remote_command(self, job_config: TrainingJobConfig) -> list[str]:
        train_command = [
            "python",
            "sam3/train/train.py",
            "-c",
            job_config.config_name,
            "--use-cluster",
            "1",
            "--num-gpus",
            str(job_config.num_gpus),
            "--num-nodes",
            str(job_config.num_nodes),
        ]
        if self.partition:
            train_command += ["--partition", self.partition]
        if self.account:
            train_command += ["--account", self.account]
        if self.qos:
            train_command += ["--qos", self.qos]
        remote = f"cd {shlex.quote(self.remote_sam3_dir)} && {shlex.join(train_command)}"
        return ["ssh", self.ssh_host, remote]

    def submit(self, job_config: TrainingJobConfig) -> str:
        raise NotImplementedError(
            "SlurmBackend is pending the answers in to-be-decided.md §B "
            "(cluster host/partition, shared filesystem, HF_TOKEN provisioning). "
            f"The command it would run: {' '.join(self.build_remote_command(job_config))}"
        )

    def poll(self, job_id: str) -> JobStatus:
        raise NotImplementedError(
            "SlurmBackend is pending to-be-decided.md §B; poll would wrap "
            "`ssh <host> squeue/sacct -j <job_id>`"
        )


def make_training_backend(name: str, runs_dir: str | Path) -> TrainingBackend:
    if name == "local":
        return LocalBackend(runs_dir)
    if name == "slurm":
        host = os.environ.get("SLURM_SSH_HOST")
        if not host:
            raise ValueError(
                "backend 'slurm' requires SLURM_SSH_HOST (see to-be-decided.md §B)"
            )
        return SlurmBackend(
            ssh_host=host,
            remote_sam3_dir=os.environ.get("SLURM_REMOTE_SAM3_DIR", "sam3"),
            partition=os.environ.get("SLURM_PARTITION") or None,
            account=os.environ.get("SLURM_ACCOUNT") or None,
            qos=os.environ.get("SLURM_QOS") or None,
        )
    raise ValueError(f"unknown training backend: {name!r}")
