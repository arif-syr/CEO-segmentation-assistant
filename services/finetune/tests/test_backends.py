"""TrainingBackend tests: command construction and poll bookkeeping only —
nothing here launches a training process."""

import json
import os
import sys
from pathlib import Path

import pytest

from finetune.backends import (
    JobStatus,
    LocalBackend,
    SlurmBackend,
    TrainingJobConfig,
    make_training_backend,
)


def job_config(tmp_path, **overrides) -> TrainingJobConfig:
    defaults = dict(
        run_id="run-abc",
        config_name="configs/segmentation_service/run-abc.yaml",
        vendor_sam3_dir=tmp_path / "vendor" / "sam3",
        experiment_log_dir=tmp_path / "runs" / "run-abc" / "experiment",
        num_gpus=2,
    )
    defaults.update(overrides)
    return TrainingJobConfig(**defaults)


def test_local_build_command_matches_upstream_cli(tmp_path):
    backend = LocalBackend(tmp_path / "runs")
    command = backend.build_command(job_config(tmp_path))
    assert command == [
        sys.executable,
        str(tmp_path / "vendor" / "sam3" / "sam3" / "train" / "train.py"),
        "-c",
        "configs/segmentation_service/run-abc.yaml",
        "--use-cluster",
        "0",
        "--num-gpus",
        "2",
    ]


def _write_job(runs_dir: Path, run_id: str, pid: int, experiment_log_dir: str = "/nope"):
    job_dir = runs_dir / run_id
    job_dir.mkdir(parents=True)
    with open(job_dir / "job.json", "w") as f:
        json.dump({"run_id": run_id, "pid": pid, "command": [],
                   "experiment_log_dir": experiment_log_dir}, f)
    return job_dir


def test_local_poll_running_while_pid_alive(tmp_path):
    backend = LocalBackend(tmp_path)
    _write_job(tmp_path, "r1", pid=os.getpid())  # our own pid: definitely alive
    assert backend.poll("r1").status == "running"


def test_local_poll_reads_exit_code(tmp_path):
    backend = LocalBackend(tmp_path)
    job_dir = _write_job(tmp_path, "r2", pid=os.getpid())
    (job_dir / "exit_code").write_text("0\n")
    assert backend.poll("r2").status == "succeeded"
    (job_dir / "exit_code").write_text("1\n")
    assert backend.poll("r2").status == "failed"


def test_local_poll_dead_pid_without_exit_code_is_failed(tmp_path):
    backend = LocalBackend(tmp_path)
    # pid 1 exists but isn't ours -> PermissionError -> treated as not-ours/dead;
    # use an absurd pid to be safe
    _write_job(tmp_path, "r3", pid=2 ** 22 + 12345)
    assert backend.poll("r3").status == "failed"


def test_local_poll_unknown_job_raises(tmp_path):
    with pytest.raises(KeyError):
        LocalBackend(tmp_path).poll("nope")


def test_local_poll_metrics_are_best_effort(tmp_path):
    backend = LocalBackend(tmp_path)
    _write_job(tmp_path, "r4", pid=os.getpid(), experiment_log_dir=str(tmp_path / "exp"))
    status = backend.poll("r4")
    assert isinstance(status, JobStatus)
    assert status.metrics == {}  # no event files (and no tensorboard installed) -> quietly empty


def test_slurm_remote_command_shape(tmp_path):
    backend = SlurmBackend(
        ssh_host="cluster.example.org",
        remote_sam3_dir="/shared/sam3",
        partition="gpu",
        account="rs-lab",
        qos="normal",
    )
    command = backend.build_remote_command(job_config(tmp_path, num_nodes=2))
    assert command[:2] == ["ssh", "cluster.example.org"]
    remote = command[2]
    assert remote.startswith("cd /shared/sam3 && ")
    assert "--use-cluster 1" in remote
    assert "--num-gpus 2" in remote
    assert "--num-nodes 2" in remote
    assert "--partition gpu" in remote
    assert "--account rs-lab" in remote
    assert "--qos normal" in remote


def test_slurm_optional_flags_omitted(tmp_path):
    backend = SlurmBackend(ssh_host="host", remote_sam3_dir="sam3")
    remote = backend.build_remote_command(job_config(tmp_path))[2]
    assert "--partition" not in remote
    assert "--account" not in remote
    assert "--qos" not in remote


def test_slurm_submit_is_stubbed_pending_open_question(tmp_path):
    backend = SlurmBackend(ssh_host="host", remote_sam3_dir="sam3")
    with pytest.raises(NotImplementedError, match="to-be-decided.md §B"):
        backend.submit(job_config(tmp_path))
    with pytest.raises(NotImplementedError, match="to-be-decided.md §B"):
        backend.poll("some-job")


def test_factory(tmp_path, monkeypatch):
    assert isinstance(make_training_backend("local", tmp_path), LocalBackend)

    monkeypatch.delenv("SLURM_SSH_HOST", raising=False)
    with pytest.raises(ValueError, match="SLURM_SSH_HOST"):
        make_training_backend("slurm", tmp_path)

    monkeypatch.setenv("SLURM_SSH_HOST", "cluster")
    monkeypatch.setenv("SLURM_PARTITION", "gpu")
    backend = make_training_backend("slurm", tmp_path)
    assert isinstance(backend, SlurmBackend)
    assert backend.partition == "gpu"

    with pytest.raises(ValueError, match="unknown training backend"):
        make_training_backend("modal", tmp_path)
