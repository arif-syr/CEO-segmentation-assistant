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
| **Map UI** | `services/web` | A web page (React + OpenLayers) showing the image on a zoomable map, with outlines on top. Talks to the API over HTTP only, through nginx at `/api`. | Always (docker compose) |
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

This is the most important flow to understand. The user drags a box around
a field (or clicks it) in the map UI:

1. **Map UI** (`services/web/src/App.jsx`, `onBox` / `onPoint`) sends the box
   or click in the image's own CRS (the API converts it to pixels):
   `POST /segment/interactive {"image_id": …, "coord_space": "image", "box": [xmin, ymin, xmax, ymax]}`
   or `"points": [{"x": 500812, "y": 4649640, "label": 1}]`.
   (`label: 1` means "this point is *on* the thing I want"; `0` would mean
   "this point is background — avoid it".) With a box, the API cuts out the
   box plus a margin at full resolution and SAM only sees that cut-out.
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
   the response says so honestly. With a box, the polygon is clipped to it.
   The polygon is then **cleaned** (`services/api/app/outline.py`): pixel
   stair-steps straightened, specks and pinholes removed, holes kept unless
   asked to fill them. The raw polygon is kept as `original_geometry`.
5. The API **saves everything** as a row in the `annotations` table —
   polygon, label, score, the exact prompt used, and a file path to the
   saved logits — with `status='proposed'` and `source='model'`. Saving
   happens *before* the human decides anything; even proposals are data.
6. The response goes back: an `annotation_id` plus a GeoJSON polygon. The UI
   opens it as the **draft** (`services/web/src/draft.js`): corners are drawn
   as handles the user can drag, add or delete, with undo. Saving sends the
   label and, if edited, the new shape (`PUT /annotations/{id}`); the API
   keeps the model's original next to it.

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

SAM-3 drops every match scoring below its own cut-off (0.5) before
returning. On satellite images the example itself scores about 0.95 and
other matches 0.3 to 0.5, so the backend lowers the cut-off for each search
to `min_score` (default `concept.min_score`, 0.3) and restores it after.
The map UI also asks the API to skip matches that repeat an outline already
on the image, including the example.

## 4. The database, in plain words

Schema: numbered files in `services/storage/migrations/`, applied by the
API at startup (`services/api/app/migrations.py`). `001_schema.sql` creates
everything; later changes are new numbered files. The tables:

- **images** — one row per registered image file: where it lives
  (`source_uri`), whether it's a `geotiff` or `png`, its coordinate system
  (`crs`, may be NULL — see §6), size, and a checksum. Registering an image
  (`POST /images`) just *reads* the file and records facts; pixels are never
  stored in the database. Provenance (`provider`, `acquired_at`, `license`,
  `source_ref`) comes from an optional `<file>.meta.json` next to the image,
  from the register request, or later from `PUT /images/{id}`.
- **annotations** — the heart of the system. One row per outline: the
  polygon (`geom`, a real PostGIS geometry), a text `label`, where it came
  from (`source`: `model`, `human_correction`, or `human_new`), the exact
  `prompt` that produced it (JSON), the model's `score`, the saved-logits
  path (`logits_uri`), review `status` (`proposed`/`accepted`/`rejected`),
  and a train/val/test `split` used later by training. When a human edits a
  model polygon's shape, `source` flips to `human_correction` — so we can
  always tell human truth apart from model guesses. The model's outline is
  kept unchanged in `original_geom`, `edit_iou` stores how much the two
  overlap (1 = no change), and `edit_method` records how the current outline
  was made (`model`, `refine_click`, `vertex_edit`, `drawn`). Geometries are
  stored with the image's EPSG code as their SRID (0 for PNGs).
- **labeled_areas** — regions of an image where someone declares that every
  object of one label is outlined (`routes/areas.py`). They move from
  `draft` to `submitted` (refused while unreviewed proposals of that label
  remain inside) to `approved` or `returned` with a reviewer's note. Only
  approved areas count as complete training data.
- **image_labels** — which labels each image is complete for (`routes/labels.py`):
  every object of that label in the image is outlined, so training can treat
  the rest of the image as "not this label". Renaming a label onto another
  merges them; the result is complete only if both were.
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
     from a different process. `SlurmBackend` copies the dataset to a
     remote cluster over ssh, submits through the trainer's own SLURM
     support, and copies results back when you poll
     ([finetune-slurm.md](finetune-slurm.md)).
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

### Showing images in a browser

`GET /images/{id}/display` (`services/api/app/display.py`) serves a
Cloud-Optimized GeoTIFF copy of each GeoTIFF: a GeoTIFF laid out so a web map
can fetch only the parts it is showing, with zoomed-out copies built in. It
is 8-bit RGB on the same pixel grid and projection, with 0 meaning "no data".
The model still reads the original file. Map clients send clicks in the
image's own CRS (`coord_space: "image"`) and the API converts them to pixels.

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

## 7. What has been run, and what is only tested

**Run for real** in the api container with a GPU and HF_TOKEN: weight
loading, interactive clicks with the logits refinement loop, text and
exemplar concept search, full-scene tiled sweeps, and `PostgresRepository`
against live PostGIS.

**Automated tests** (`pytest services`, no GPU, network, weights or
database): all API routes with the model replaced by `MockBackend` and the
database by `InMemoryRepository` (`services/api/tests/api_test_support.py`);
mask-to-polygon and CRS math; the full COCO export; training command and
config generation for both backends, with ssh scripted for SLURM; the map
UI's coordinate handling, draft editing (corners, undo), layer visibility and suggestion queue (`npm test` in
`services/web`).

Also run live (2026-10-01), through the map UI's nginx: image display copies
with partial downloads, clicks sent in the image's own CRS,
`/annotations/geojson`, labeled areas and the submit rule. Box prompts on a Sentinel-2
scene (full-resolution cut-out, outline clipped to the box and cleaned from
93 to 17 corners), re-cleaning with fill holes and smoothing, the
complete-per-label rule, and label renaming.

The map UI has been used in a real browser (Firefox) for every tool above.

Also run live (2026-10-14): schema setup from `001_schema.sql` on an empty
database; find similar with an example and the lower score cut-off (23 new
matches on the Iowa scene, the example itself skipped); bulk reject and
delete; starting over on an image.

**Only unit-tested so far:** saving tiled-sweep results as annotations, a
training run, adapter extraction, held-out
evaluation, HF Hub publishing, and `SlurmBackend` against a real cluster.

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

## 9. Known gaps

See [open-questions.md](open-questions.md).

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
