# Architecture report — SAM-3 remote-sensing segmentation service

*Written in plain English for someone new to this codebase (and fairly new to
software engineering). Every claim here points at the file that implements it,
so you can read along.*

---

## 1. What this project is, in three sentences

This service helps a person draw accurate outlines ("masks") around things in
satellite and aerial images — fields, forests, and so on — by letting an AI
model called **SAM-3** do the first draft and letting the human correct it.
Every outline the human accepts or fixes is saved to a database in a
structured way. Later, that saved data is used to **re-train the model
itself**, so the first drafts keep getting better.

That last part is the whole point. SAM-3 out of the box is mediocre at
satellite imagery. A one-shot demo would be easy and useless. The value is
the loop: *propose → correct → save → retrain → propose better*. People call
this a **data flywheel**.

## 2. The big picture

![System overview](architecture.svg)

There are four runnable pieces plus two supporting folders:

| Piece | Folder | What it is | When it runs |
|---|---|---|---|
| **API** | `services/api` | A web server (FastAPI). The brain. Loads SAM-3, answers segmentation requests, and is the only thing allowed to write to the database. | Always (docker compose) |
| **UI** | `services/ui` | A web page (Gradio) where the human clicks on images and reviews results. It only talks to the API over HTTP — it has no direct access to the model or database. | Always (docker compose) |
| **Database** | `services/storage` | Postgres with the PostGIS extension (adds geometry types, so a polygon is a first-class database value). Holds all images metadata, annotations, jobs, and training-run records. | Always (docker compose) |
| **Fine-tune CLI** | `services/finetune` | A command-line tool (`seg-finetune`) with one subcommand per training stage. Not a server — you run a command, it does one job, it exits. | Only when you run it |
| **Vendored model code** | `vendor/sam3` | A pinned copy of Meta's official SAM-3 repository. We need its *training* code and config files, which are not included in the pip-installable package. We never edit it. | Imported by finetune |
| **Shared data folder** | `/data` (a Docker volume) | Image files, saved model "memory" (logits), job outputs, exported datasets. Mounted into api, ui, and finetune containers at the same path so file paths stored in the database work everywhere. | — |

Why this shape? Two rules from the build spec drove it:

1. **Standalone and local-first.** One machine, one GPU, one
   `docker compose up`. No cloud services required.
2. **Reuse, don't rebuild.** The hard geospatial plumbing (reading GeoTIFFs,
   tiling huge scenes, converting masks to polygons) comes from an existing
   library called **samgeo**; the training loop comes from Meta's own repo.
   Our code is mostly glue, interfaces, and bookkeeping — on purpose.

## 3. How one click becomes a polygon (follow a request through)

This is the most important flow to understand. The user clicks a field in the
UI:

1. **UI** (`services/ui/ui/app.py`, `on_click`) captures the pixel the user
   clicked and sends it to the API:
   `POST /segment/interactive {"image_id": …, "points": [{"x": 812, "y": 640, "label": 1}]}`.
   (`label: 1` means "this point is *on* the thing I want"; `0` would mean
   "this point is background — avoid it".)
2. **API route** (`services/api/app/routes/segment.py`) looks the image up in
   the database, checks the request makes sense (for example: you may not use
   longitude/latitude coordinates on an image that has no georeferencing),
   and takes a lock so only one request uses the GPU at a time.
3. **Backend** (`services/api/app/backends/samgeo_backend.py`) hands the
   point to SAM-3 through samgeo's `predict_inst(...)`. The model returns
   three things: candidate **masks** (true/false grids the size of the
   image), a **score** for each (how confident it is), and **logits** — a
   small 256×256 grid of raw numbers that acts like the model's rough
   memory of the mask.
4. The best mask is converted to a **polygon** (`services/api/app/geo.py`,
   `mask_to_geojson`). If the image is a GeoTIFF, the polygon's coordinates
   are converted to real-world map coordinates using the georeferencing
   stored in the file. If it's a plain PNG, they stay as pixel numbers, and
   the response says so honestly.
5. The API **saves everything** as a row in the `annotations` table —
   polygon, label, score, the exact prompt used, and a file path to the
   saved logits — with `status='proposed'` and `source='model'`. Saving
   happens *before* the human decides anything; even proposals are data.
6. The response goes back: an `annotation_id` plus a GeoJSON polygon. The UI
   draws it over the image (`services/ui/ui/overlay.py`).

### The correction step (why logits are saved)

If the outline is wrong, the user just clicks again. The UI sends the new
click **plus `prior_annotation_id`** — the id of the wrong proposal. The API
loads that proposal's saved logits from `/data` and feeds them back into
SAM-3 together with the new click (step 3's `mask_input` parameter). The
model refines its own previous answer instead of starting over. This is the
"use old masks to make new, better ones" loop, and it's why every
interactive prediction writes a `.npy` logits file.

![The annotation loop](annotation-loop.svg)

### "Find similar" (exemplars)

Once the user *accepts* one good mask of, say, a field, they can ask the
model to find **every other field-looking thing in the image** using that
mask as a visual example (an "exemplar"). No retraining involved — SAM-3 has
a second head (its "concept" head) that takes examples-plus-optional-text as
the prompt.

Implementation note, because it's the one place we dug below our wrapper
library: samgeo's `SamGeo3` class only accepts *text* concept prompts. We
confirmed by reading Meta's source that the underlying processor has the
missing piece — `Sam3Processor.add_geometric_prompt(box, label, state)` in
`vendor/sam3/sam3/model/sam3_image_processor.py` — which takes one box per
call, positive or negative, with or without text. So
`SamGeoBackend._concept_with_exemplars` calls that directly. The API resolves
an exemplar reference (an accepted annotation's id) to its bounding box in
pixels, normalizes it to the 0–1 range the processor expects, and passes it
through. Negative exemplars ("not things like this") are supported too.

## 4. The database, in plain words

Schema file: `services/storage/init/001_init.sql`. Four tables:

- **images** — one row per registered image file: where it lives
  (`source_uri`), whether it's a `geotiff` or `png`, its coordinate system
  (`crs`, may be NULL — see §6), size, and a checksum. Registering an image
  (`POST /images`) just *reads* the file and records facts; pixels are never
  stored in the database.
- **annotations** — the heart of the system. One row per outline: the
  polygon (`geom`, a real PostGIS geometry), a text `label`, where it came
  from (`source`: `model`, `human_correction`, or `human_new`), the exact
  `prompt` that produced it (JSON), the model's `score`, the saved-logits
  path (`logits_uri`), review `status` (`proposed`/`accepted`/`rejected`),
  and a train/val/test `split` used later by training. When a human edits a
  model polygon's shape, `source` flips to `human_correction` — so we can
  always tell human truth apart from model guesses.
- **jobs** — bookkeeping for long-running work (currently: full-scene tiled
  sweeps). A job row is created *before* work starts, so the "is it done
  yet?" URL keeps working even if the API restarts mid-job.
- **training_runs** — one row per fine-tune attempt: status, which backend
  ran it (local or slurm), a snapshot of which annotations went in, final
  metrics, and — on success — `hf_checkpoint_ref`, the published adapter's
  address.

Two deliberate additions beyond the original spec: `logits_uri` (without it
the correction loop can't work across requests) and the `jobs` table
(without it a poll URL dies with the process).

## 5. The fine-tuning pipeline

![Fine-tune pipeline](finetune-pipeline.svg)

Everything is a subcommand of `seg-finetune` (`services/finetune/finetune/cli.py`):

1. **export** (`coco_export.py`) — reads *accepted* annotations from the
   database and writes them as a **COCO dataset** (a standard folder format:
   images plus a JSON file listing outlines) in `train/valid/test`
   subfolders — the exact shape Meta's training code loads. Map-coordinate
   polygons are converted to pixel coordinates here. Annotations that don't
   yet have a train/val/test assignment get one, **grouped by image** (all
   outlines of one scene go in the same split, so the test set can't be
   contaminated by near-copies of training scenes), and the assignment is
   written *back* to the database so it never changes between runs.
   The database is read through a small interface called `DatasetSource`
   (`dataset_source.py`), so a future "import labels from Collect Earth
   Online" adapter can slot in without changing the exporter.
2. **train** (`backends.py`, `run_config.py`) — generates a config file for
   Meta's training program and launches it. Two important tricks:
   - **LoRA** (`lora.py`): instead of re-training the whole huge model
     (slow, needs lots of data, easy to ruin), we *freeze* all of SAM-3's
     weights and bolt small trainable "adapter" matrices onto ~its attention
     layers. Only those train. The result is a few megabytes instead of
     gigabytes. Meta's repo has no adapter support, so this module is the
     entire integration — and it hooks in *by config* (the training config's
     `model:` section points at our `build_sam3_lora_image_model` function)
     rather than by editing Meta's code.
   - **Pluggable compute** (`TrainingBackend`): `LocalBackend` runs training
     as a subprocess on this machine and tracks it with files on disk (a
     `job.json`, a log, an exit-code file) so you can ask about it later
     from a different process. `SlurmBackend` (for a remote cluster) is a
     stub: the exact ssh command it would run is already built and tested,
     but submission raises an error until the open questions in
     `to-be-decided.md` §B (which cluster? which partition?) are answered.
3. **status** — is it still running? Plus the latest loss numbers, read from
   the TensorBoard files the trainer already writes (`tb_metrics.py` — we
   read their format rather than inventing our own progress logging).
4. **extract** — the trainer saves a full checkpoint; this pulls out just
   the LoRA weights into a small `adapter_model.bin` + `adapter_config.json`.
5. **evaluate** (`evaluate.py`) — **the required honesty step.** Runs both
   the plain base model and base+adapter over the held-out `test` split and
   compares mask overlap (IoU — intersection over union, 1.0 = perfect).
   If the adapter doesn't beat the base, the CLI says so and you don't ship
   it. A fine-tuned checkpoint is never called "better" on vibes.
6. **publish** (`publish.py`) — uploads the adapter folder to a Hugging Face
   Hub repository, tagged with the run id, and records that address in
   `training_runs.hf_checkpoint_ref`.

Serving the result is a **configuration change, not a code change**: set
`model.adapter_ref: "your-org/repo@run-<id>"` in `config/settings.yaml` and
restart the API. It downloads the adapter and applies it on top of the base
model at startup (`samgeo_backend.py`, `_load_adapter`).

## 6. The coordinate honesty rule (GeoTIFF vs PNG)

A **GeoTIFF** is an image that knows where it is on Earth: it carries a
coordinate reference system (CRS) and a transform mapping pixels to map
coordinates. A **PNG** knows nothing. This service's rule, enforced
everywhere:

- GeoTIFF in → polygons out in **real map coordinates**, CRS recorded.
- PNG in → `crs` stored as NULL (there's even a database constraint
  forbidding a PNG from having one), polygons stay in **pixel coordinates**,
  every API response carries `coord_space: "pixel"` so no client can
  mistake pixels for longitude/latitude, and asking for lon/lat prompts on a
  PNG is rejected with an error.

We never invent georeferencing. A wrong "where" is worse than an honest
"don't know."

## 7. What is actually tested, and what is written but never run

This code was written under a strict rule: **no model downloads, no GPU use,
no network calls to model services.** So the codebase splits cleanly in two:

**Tested for real (87 automated tests, run with `pytest`):**
- All API routes, request checking, persistence, and the async job
  lifecycle — with the model swapped for a scripted fake (`MockBackend`) and
  the database swapped for an in-memory fake (`InMemoryRepository`), both in
  `services/api/tests/api_test_support.py`.
- Mask→polygon conversion and CRS↔pixel math, with hand-checkable numbers.
- The whole COCO export, end to end, from fixture rows to files on disk.
- Training-command construction for both backends (the exact argv, never
  executed), config generation, split assignment.
- The UI's HTTP client (against a fake transport), image rendering, overlay
  drawing, and that the Gradio page builds.

**Written, reviewed against source, but never executed (needs GPU/token):**
- `SamGeoBackend` — every real SAM-3 call.
- The training run itself, adapter extraction, evaluation, publishing.
- `PostgresRepository` against a live database (the SQL is real; the first
  `docker compose up` exercises it).

Every unexecuted path is marked with a "NOT executed in the authoring
session" note in its docstring, and the README lists the exact order to run
things for the first time and what each step needs.

## 8. Design decisions worth knowing (and why)

- **The UI is deliberately dumb.** It cannot touch the database or the
  model. Everything goes through the API. This means the API is the single
  place where rules are enforced, and any future client (a QGIS plugin, a
  script) gets identical behavior.
- **Interfaces only where a swap is real.** There are exactly three seams:
  `Backend` (model — because a model swap was an explicit stakeholder ask),
  `DatasetSource` (where labels come from — because the CEO question is
  open), and `TrainingBackend` (where training runs — because the cluster
  question is open). No speculative interfaces anywhere else.
- **Vendored, pinned, untouched.** Meta's repo is copied into `vendor/sam3`
  at a recorded commit (`vendor/sam3/VENDORED.md`). We add generated config
  files into one dedicated subfolder of it (its config loader can only see
  configs inside its own tree) and change nothing else, so updating the
  vendor copy later is safe.
- **Settings vs secrets.** Tunable numbers (tile size, LoRA rank, which
  checkpoint to serve) live in `config/settings.yaml`; secrets and
  machine-specific values (passwords, tokens, paths) live in `.env`. Neither
  is in code.
- **Long work is never tied to an HTTP request.** A whole-scene sweep might
  take many minutes; `/segment/tiled` returns a job id in milliseconds and
  the work happens in the background, serialized onto the single GPU.
- **Persist first, judge later.** Model proposals are saved *before* the
  human reviews them. Rejected ones keep `status='rejected'` instead of
  being deleted — future training may want negative examples.

## 9. Known gaps and what would come next

1. **Nothing model-touching has run yet.** First `docker compose up
   storage api ui` with a GPU + HF_TOKEN is the moment of truth for the
   samgeo/sam3 integration (APIs were verified by reading the installed
   sources, not by execution).
2. **Exemplar path is source-verified but unexecuted** — same category: the
   processor call sequence was read from Meta's code, not run.
3. **SLURM training** is stubbed pending answers about the cluster
   (`to-be-decided.md` §B).
4. **CEO label import** (`CEOPostgresAdapter`) is deliberately not written
   until someone confirms CEO projects contain real polygon labels
   (`to-be-decided.md` §A).
5. **Training-progress plots in the UI** — the metrics reader exists and
   `seg-finetune status` uses it; a small API endpoint + UI chart would be
   the natural next increment.
6. **The checkpoint filename** the trainer writes should be confirmed on the
   first real run (the README assumes `checkpoints/checkpoint.pt`).

## 10. Glossary

| Term | Meaning here |
|---|---|
| **SAM-3** | "Segment Anything Model 3", Meta's image-segmentation AI. Given a prompt (point, box, text, or example), it outlines objects. |
| **Mask** | A true/false grid the size of the image: "these pixels are the object." |
| **Polygon / GeoJSON** | The outline of a mask as a list of corner coordinates, in a standard JSON format that GIS tools understand. |
| **Logits** | The model's raw, pre-decision numbers for a mask, at low resolution. Saved so a later request can hand the model back its own memory for refinement. |
| **Exemplar** | An example object ("more things like *this* box") used as a prompt for the concept head. Can be negative ("not like this"). |
| **GeoTIFF / CRS** | An image format carrying georeferencing; a CRS (coordinate reference system) defines what its coordinates mean on Earth. |
| **PostGIS** | Postgres extension adding geometry column types and spatial functions. |
| **COCO format** | A widespread convention for storing images + object outlines as a JSON file; what Meta's training code eats. |
| **LoRA / adapter** | "Low-Rank Adaptation": tiny trainable matrices added to a frozen model. Cheap to train, small to store and share. |
| **Frozen backbone** | The main model's weights are locked during training; only adapters learn. |
| **Held-out test split** | Data the training never sees, reserved for the final fair comparison. |
| **IoU** | Intersection-over-Union: overlap between predicted and true mask, 0–1. |
| **Hydra config** | The YAML-based configuration system Meta's trainer uses; `${...}` values are filled in at run time. |
| **Tiled inference** | Cutting a huge scene into overlapping tiles so nothing is downscaled, then stitching results. |
| **Data flywheel** | Corrections make training data → training makes better proposals → better proposals are cheaper to correct → repeat. |
