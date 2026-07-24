# Vendored: facebookresearch/sam3

- Upstream: https://github.com/facebookresearch/sam3.git
- Commit: `46957e47805eaa273f4aa7bbbd25a88bca9108ce` (2026-07-15)
- Copied from the local checkout at `SAM-chatbot/sam3` with `.git` stripped
  (provenance recorded here instead of as a submodule/gitlink).

## Why the full checkout and not the PyPI `sam3` package

Verified against this repo's `pyproject.toml`/`MANIFEST.in`: the PyPI wheel
ships importable `sam3.train.*` code but **not** the 37 training YAML configs
under `sam3/train/configs/`, nor `scripts/` or `README_TRAIN.md` — exactly
what a fine-tune job copies and adapts. Inference (services/api) does not need
this checkout; only services/finetune does.

## Local policy

- Treat as a read-only dependency. Do not edit upstream files; the LoRA/PEFT
  integration lives entirely in `services/finetune/finetune/` and hooks in via
  Hydra `_target_` config, not by patching this tree.
- One sanctioned exception: generated run configs are written under
  `sam3/train/configs/segmentation_service/` at job-submission time, because
  `train.py` resolves `-c` paths via `initialize_config_module("sam3.train")`
  and can only see configs inside this tree. That directory is ours; the rest
  is upstream's.
- To update: re-clone upstream at a newer commit, re-strip `.git`, update the
  commit hash here, and re-run the finetune test suite.
