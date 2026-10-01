# Fine-tuning on the SLURM cluster

`seg-finetune train --backend slurm` copies the exported dataset to the
cluster over ssh/rsync, then runs the vendored `train.py --use-cluster 1`,
which submits the job through submitit. `seg-finetune status --backend slurm`
reads the job state from `sacct` and pulls TensorBoard events (and, once the
job succeeds, checkpoints) back into `runs/<run_id>/experiment/`. After that,
`extract`, `evaluate` and `publish` work the same as for a local run.

Status: implemented and unit-tested. Not yet pointed at a real cluster.

## Requirements

- **VPN connected.** The cluster is reachable only over VPN. Every command
  fails fast with a message that says so when it is not.
- Key-based ssh (no password prompt). Define a host alias in `~/.ssh/config`
  (user, key, any `ProxyJump`) and use that alias as `SLURM_SSH_HOST`.
- Run the SLURM commands from the host, not the `finetune` container, so they
  use your VPN and ssh keys:

```bash
uv pip install --python .venv/bin/python -e services/finetune
```

## One-time setup on the cluster

On a login node, under a directory on the shared filesystem:

```bash
git clone git@github.com:arif-syr/CEO-segmentation-assistant.git segsvc
cd segsvc
python -m venv .venv
.venv/bin/pip install -e "vendor/sam3[train]" -e services/finetune
.venv/bin/huggingface-cli login                      # gated facebook/sam3 weights
.venv/bin/huggingface-cli download facebook/sam3     # in case compute nodes have no internet
```

## Point the service at it

In `.env`:

```bash
SLURM_SSH_HOST=<ssh alias>
SLURM_REMOTE_ROOT=/shared/path/segsvc
SLURM_REMOTE_PYTHON=/shared/path/segsvc/.venv/bin/python
SLURM_PARTITION=<partition>
SLURM_ACCOUNT=<account, if required>
SLURM_QOS=<qos, if required>
```

Then check everything without submitting:

```bash
set -a; . ./.env; set +a
.venv/bin/seg-finetune slurm-check
```

It checks ssh/VPN, the remote checkout, the remote Python imports, `sbatch`
and `sacct`, and the HF token.

## Run

```bash
DSN=postgresql://segsvc:<password>@localhost:5432/segmentation
.venv/bin/seg-finetune export --dsn "$DSN" --out data/datasets
.venv/bin/seg-finetune train --backend slurm --dataset-dir data/datasets/remote_sensing \
    --vendor-sam3 vendor/sam3 --runs-dir data/runs --num-gpus 1 --dsn "$DSN"
.venv/bin/seg-finetune status --backend slurm --runs-dir data/runs --run-id <run_id>
```

Remote layout per run: `<SLURM_REMOTE_ROOT>/runs/<run_id>/{dataset,experiment}`.
The SLURM time limit and CPUs come from the `submitit:` block in
`services/finetune/finetune/configs/sam3_rs_lora.yaml`.
