# segmentation-service

Standalone, local-first SAM-3 segmentation service for remote-sensing imagery.
Users prompt SAM-3 (clicks/boxes/text), correct what it proposes, and every
accepted or corrected mask is persisted as structured training data that later
fine-tunes SAM-3 itself (LoRA adapters on a frozen backbone). The
correction-and-persist loop is the point of the project, not a nice-to-have.

Built from the spec in `SAM-chatbot/BUILD_PROMPT.md`; open questions live in
`SAM-chatbot/to-be-decided.md` (CEO data format → `DatasetSource` seam;
remote training cluster → `TrainingBackend` seam).

## ⚠️ What has and hasn't been run

This codebase was written under a hard constraint: **no model downloads, no
model execution, no GPU time, no Hugging Face Hub calls.** Concretely:

| Verified in the authoring session | NOT yet executed (needs you) |
|---|---|
| 87 unit/integration tests (model layer mocked, DB in-memory-faked) | `docker compose up` of any service |
| `py_compile` of all Python; `docker compose config`; YAML validity | Real SAM-3 inference (SamGeoBackend), incl. the exemplar path |
| COCO export end-to-end with fixture rows, incl. CRS→pixel conversion | A real training run, held-out eval, adapter extraction |
| Local/SLURM training command shapes vs the vendored `train.py` CLI | HF Hub publish; PostgresRepository against live PostGIS |
| UI helpers (HTTP client, raster rendering, overlays, Blocks build) | The UI against a live API (browser session) |

Code paths that need weights/GPU/network are complete and carry a
`NOT executed in the authoring session` marker in their docstrings.

## Layout

```
docker-compose.yml       storage (PostGIS) + api (GPU) + ui + finetune (profile)
config/settings.yaml     tunables: model/checkpoint choice, tile size, LoRA hparams
.env.example             secrets: DB password/DSN, HF_TOKEN, SLURM_* (copy to .env)
services/
  api/                   FastAPI: /healthz, /images, /segment/{interactive,concept,tiled},
                         /segment/jobs/{id}, /annotations  (tests: services/api/tests)
  storage/init/          PostGIS schema (images, annotations, training_runs, jobs)
  ui/                    Gradio app on port 7860 — click/refine/accept/find-similar,
                         tiled jobs, annotation browser. HTTP-only client of the api.
  finetune/              seg-finetune CLI: export → train → status → extract →
                         evaluate → publish  (tests: services/finetune/tests)
vendor/sam3/             pinned facebookresearch/sam3 checkout (see VENDORED.md)
docs/                    architecture.md (plain-English report) + SVG diagrams
```

## Running the tests (no GPU, no network, no DB needed)

```bash
uv venv .venv --python 3.12
uv pip install -e services/api -e services/finetune pytest httpx
.venv/bin/python -m pytest services/api/tests services/finetune/tests
```

## Running it for real — order, credentials, hardware

### 0. One-time prerequisites
- **HF_TOKEN** with the accepted license for the gated
  [facebook/sam3](https://huggingface.co/facebook/sam3) weights → `.env`.
- NVIDIA GPU + [NVIDIA container toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/)
  (a single consumer GPU is sufficient for inference).
- `cp .env.example .env` and fill in `POSTGRES_PASSWORD`, `DATABASE_URL`, `HF_TOKEN`.

### 1. Storage + API + UI (GPU, HF_TOKEN)
```bash
docker compose up -d storage        # schema auto-applies on first boot
docker compose up -d api            # first start downloads gated weights; watch:
curl localhost:8000/healthz         # {"status":"loading"} → {"status":"ready"}
docker compose up -d ui             # then open http://localhost:7860
```
First real exercise of `PostgresRepository` and `SamGeoBackend` happens here —
if samgeo/sam3 have drifted from the pinned signatures (`SamGeo3`,
`predict_inst`, `generate_masks_tiled`), this is where it shows.

### 2. Use the loop
```bash
# register a GeoTIFF (path must be visible inside the api container, e.g. under ./data)
curl -X POST localhost:8000/images -d '{"source_uri":"/data/scene.tif"}' -H 'content-type: application/json'
# click → polygon (+persisted proposal); refine by passing prior_annotation_id back
curl -X POST localhost:8000/segment/interactive -d '{"image_id":"…","points":[{"x":812,"y":640,"label":1}]}' …
# accept/correct → this is what builds the training set
curl -X PUT localhost:8000/annotations/{id} -d '{"status":"accepted","label":"field"}' …
```
`/segment/concept` takes text and/or visual exemplars — an accepted
annotation's id or a raw pixel box, positive or negative. Exemplar prompting
goes through `Sam3Processor.add_geometric_prompt` in the vendored repo
(samgeo's own wrapper is text-only; confirmed by source reading, unexecuted
like all model paths). Requires the `meta` samgeo backend (the default).

### 3. Fine-tune (GPU box; DB reachable; HF_TOKEN)
```bash
alias ft='docker compose --profile finetune run --rm finetune'
ft export --dsn "$DATABASE_URL" --out /data/datasets          # no GPU needed
ft train  --dataset-dir /data/datasets/remote_sensing \
          --vendor-sam3 /srv/vendor/sam3 --runs-dir /data/runs \
          --dsn "$DATABASE_URL"                               # GPU + HF_TOKEN
ft status --runs-dir /data/runs --run-id <run_id>             # loss via TensorBoard events
ft extract  --checkpoint /data/runs/<run_id>/experiment/checkpoints/checkpoint.pt \
            --out /data/runs/<run_id>/adapter
ft evaluate --dataset-dir /data/datasets/remote_sensing \
            --adapter-dir /data/runs/<run_id>/adapter         # REQUIRED before publish:
                                                              # base vs adapter held-out IoU
ft publish  --adapter-dir /data/runs/<run_id>/adapter --run-id <run_id> \
            --metrics /data/runs/<run_id>/adapter/metrics.json \
            --dsn "$DATABASE_URL"                             # network: HF Hub; needs HF_ADAPTER_REPO
```
Then serve the adapter by setting `model.adapter_ref: "<repo>@run-<run_id>"`
in `config/settings.yaml` and restarting the api — checkpoint selection is
config, not code. Do **not** serve an adapter whose `evaluate` output says
`adapter_improves_mean_iou: false`.

`--backend slurm` is a stub until `to-be-decided.md` §B is answered
(`SlurmBackend.build_remote_command()` already produces the correct
`ssh … train.py --use-cluster 1` invocation; `submit()` raises).

## Design notes worth knowing

- **PNG vs GeoTIFF honesty:** PNGs register with `crs=NULL` (DB-enforced),
  their polygons are pixel-space, and `lonlat` prompts against them are 422s.
  Nothing ever fabricates georeferencing.
- **Refinement loop:** every interactive prediction stores its low-res logits
  (`annotations.logits_uri`); `prior_annotation_id` feeds them back as SAM's
  `mask_input` with the correcting click.
- **Vendored sam3, not PyPI:** the wheel lacks the training configs
  (`vendor/sam3/VENDORED.md`). The LoRA integration never patches upstream —
  it enters via Hydra `_target_: finetune.lora.build_sam3_lora_image_model`.
- **Split hygiene:** export assigns unassigned annotations to train/val/test
  grouped *by image* (no scene leakage), writes assignments back to the DB so
  the held-out test set is stable, and the training config never touches
  `test/` — only `seg-finetune evaluate` does.
