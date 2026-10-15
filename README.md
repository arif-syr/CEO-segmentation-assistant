# segmentation-service

Standalone, local-first SAM-3 segmentation service for remote-sensing imagery.
Users prompt SAM-3 (clicks/boxes/text), correct what it proposes, and every
accepted or corrected mask is persisted as structured training data that later
fine-tunes SAM-3 itself (LoRA adapters on a frozen backbone). The
correction-and-persist loop is the point of the project, not a nice-to-have.

Open questions and known gaps: [docs/open-questions.md](docs/open-questions.md).
Stakeholder ask: [docs/wishlist.md](docs/wishlist.md).

## What works today

The inference half is **running and proven**: SAM-3 weights load on the local GPU,
interactive point prompting, text-prompt concept search, and exemplar-based "find
similar" all work against real imagery, with every proposal persisted to PostGIS.

| Exercised for real | Not yet run |
|---|---|
| SAM-3 weight load; `/healthz` ready contract | A training run (`seg-finetune train`) |
| Interactive point prompts + logits refinement loop | Adapter extraction, held-out eval, HF Hub publish |
| Text and exemplar `/segment/concept` | `SlurmBackend` against the real cluster ([docs/finetune-slurm.md](docs/finetune-slurm.md)) |
| Full-scene tiled sweeps on GeoTIFF | CEO label import ([open-questions §A](docs/open-questions.md)) |
| `PostgresRepository` against live PostGIS, incl. schema setup at startup | Saving tiled-sweep results as annotations (unit-tested only) |
| Through the map UI's server (port 8081): image display, clicks in map coordinates, `/annotations/geojson`, labeled areas | |
| Box prompts on Sentinel-2 (93 → 17 corners after cleaning), re-cleaning, complete-per-label, label rename (migration 005) | |

Fine-tuning code is complete and unit-tested (dataset export runs end-to-end on
fixtures), but no checkpoint has been trained yet — there isn't enough accepted
annotation volume to make one meaningful.

## Inspecting the data

Two tools, for two different questions.

**"What rows are in the database?"** — Adminer, opt-in so it never starts by default:

```bash
docker compose --profile tools up -d adminer   # → http://localhost:8080
```
Log in with System `PostgreSQL`, Server `storage`, and the `POSTGRES_*` credentials
from `.env`.

**"Do these polygons actually line up with the imagery?"** — **QGIS**, which is the
right tool and worth the install. It speaks PostGIS natively: *Layer → Add Layer →
Add PostGIS Layer*, connect to `localhost:5432`, and add the `annotations` table.
It will draw the geometries on a map, over your GeoTIFF, so you can see whether a
mask is genuinely following a field boundary. A table view cannot tell you that.

Quick counts without leaving the terminal:

```bash
docker exec segmentation-service-storage-1 psql -U segsvc -d segmentation \
  -c "SELECT prompt->>'type' AS prompt, status, count(*) FROM annotations GROUP BY 1,2 ORDER BY 3 DESC;"
```

## Layout

```
docker-compose.yml       storage (PostGIS) + api (GPU) + ui + finetune (profile)
config/settings.yaml     tunables: model/checkpoint choice, tile size, LoRA hparams
.env.example             secrets: DB password/DSN, HF_TOKEN, SLURM_* (copy to .env)
services/
  api/                   FastAPI: /healthz, /images, /segment/{interactive,concept,tiled},
                         /segment/jobs/{id}, /annotations, /annotations/geojson
                         (tests: services/api/tests)
  storage/migrations/    PostGIS schema: 001_schema.sql, applied by the api at startup
  web/                   React + OpenLayers map UI on port 8081 (nginx; /api is
                         forwarded to the api). Dev: npm run dev, tests: npm test
  finetune/              seg-finetune CLI: export → train → status → extract →
                         evaluate → publish  (tests: services/finetune/tests)
vendor/sam3/             pinned facebookresearch/sam3 checkout (see VENDORED.md)
docs/                    architecture.md + SVG diagrams, open-questions.md,
                         useful_notes.md, finetune-slurm.md, wishlist.md
scripts/                 download_sentinel2.py: free Sentinel-2 test images
data/                    runtime volume, mounted into api/ui/finetune at /data
  images/                source imagery — drop files here and they self-register
  logits/                saved low-res masks, for the click-refinement loop
  display/               browser-ready copies of GeoTIFFs (rebuilt if deleted)
  crops/                 cut-outs around box prompts (rebuilt if deleted)
  outputs/               tiled job artifacts, one folder per job
```

Drop a GeoTIFF or PNG into `data/images/` and it appears in the UI on the next
page load or "Rescan folder" (`POST /images/scan`), or use "Upload…"
(`POST /images/upload`) — no path typing, no manual registration.
An optional `<file>.meta.json` next to it records provenance (`provider`,
`acquired_at`, `license`, `source_ref`); `scripts/download_sentinel2.py`
writes one for every image it downloads.

## Running the tests (no GPU, no network, no DB needed)

```bash
uv venv .venv --python 3.12
uv pip install -e services/api -e services/finetune pytest httpx
.venv/bin/python -m pytest services
cd services/web && npm ci && npm test   # map UI helpers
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
docker compose up -d storage
docker compose up -d api            # creates the schema on first start;
                                    # first start downloads gated weights (kept in the
                                    # hfcache volume afterwards); watch:
curl localhost:8000/healthz         # {"status":"loading"} → {"status":"ready"}
docker compose up -d web            # map UI: http://localhost:8081
```

### Using the map UI
Open http://localhost:8081 and press **?** for the full guide. In short:
pick an image, look around with **Pan / select** (click any outline to open
it), mark one object with **Box** (drag a rectangle around it; optionally type what
to look for, e.g. "pepper field") or **Click**,
adjust the outline, type or pick a label, and **Save**. On the **Review** tab,
tick the label under "Complete for this image" once every one of them is
outlined.

Adjusting: drag the white corners, click an edge to add a corner, select a
corner and press Delete. Shift+click a second corner and press **Straighten**
(S) to replace everything between them with a straight line, which also cuts
off a wrong lobe at its neck. Click inside a hole and press Delete to fill it.
**Erase** / **Add** cut out or merge in a shape you draw; **Simplify** drops
nearly-in-line corners. **Discard** / **Reject** keep a wrong outline as a
training example; **Delete** removes it for good.

The Table, Suggestions and Sweep tabs accept, reject or delete many outlines
at once. "Start over on this image" (left) deletes everything outlined on
the image. The theme button (top) switches between light and dark.

### Upgrading an existing database
Schema changes are numbered files in `services/storage/migrations/`; the api
applies any new ones when it starts. Back up first:
```bash
docker exec segmentation-service-storage-1 pg_dump -U segsvc segmentation \
  > backups/segmentation-$(date +%Y%m%d-%H%M%S).sql
docker compose up -d --build api
```

### 2. Use the loop
```bash
# register a GeoTIFF (path must be visible inside the api container, e.g. under ./data)
curl -X POST localhost:8000/images -d '{"source_uri":"/data/scene.tif"}' -H 'content-type: application/json'
# click → polygon (+persisted proposal); refine by passing prior_annotation_id back
curl -X POST localhost:8000/segment/interactive -d '{"image_id":"…","points":[{"x":812,"y":640,"label":1}]}' …
# accept/correct → this is what builds the training set
curl -X PUT localhost:8000/annotations/{id} -d '{"status":"accepted","label":"field"}' …
```
`/segment/concept` takes text and/or visual exemplars: an accepted
annotation's id or a raw pixel box, positive or negative. Exemplar prompting
goes through `Sam3Processor.add_geometric_prompt` in the vendored repo
(samgeo's own wrapper is text-only). Requires the `meta` samgeo backend (the
default). Matches scoring below `min_score` are dropped (default
`concept.min_score` in `config/settings.yaml`, 0.3; SAM-3's own default of
0.5 usually leaves only the example itself). `skip_existing: true` leaves out
matches that overlap an outline already on the image by 0.5 or more.

A `region` on `/segment/concept` searches only inside that box, at full
resolution, and clips results to it (the map UI's Box tool with "Look for").

A `box` on `/segment/interactive` limits SAM to that rectangle: the API cuts
out the box plus a margin at full resolution (cached in `data/crops/`), runs
SAM on the cut-out instead of the shrunken whole image, and clips the outline
to the box. Clicks sent with the same box refine within the same cut-out.

Every outline from the model is cleaned before it is shown (`app/outline.py`):
pixel stair-steps straightened, specks under 2% of the outline and pinholes
removed, holes kept unless `cleanup.fill_holes` is set, optional
`cleanup.smoothing` (`light`, `strong`). The raw model outline is stored as
`original_geometry`; `POST /annotations/{id}/clean` rebuilds the outline from
it with new settings.

`DELETE /annotations/{id}` removes an outline for good (with its saved mask
file); setting `status: rejected` instead keeps it as a negative example.
`POST /annotations/bulk` accepts (optionally under one label), rejects or
deletes a list of outlines. `POST /images/{id}/reset` deletes all outlines,
labeled areas and complete marks on one image; the image stays.

`/segment/tiled` saves every polygon from a finished sweep as a `proposed`
annotation tagged with the job id. `DELETE /segment/jobs/{id}/annotations`
discards a sweep's unreviewed proposals.

`GET /images/{id}/display` serves the image to a browser map: for GeoTIFFs
a Cloud-Optimized GeoTIFF copy (8-bit RGB, same projection, built on first
request under `data/display/`), for PNGs the file itself. Map clients send
clicks with `"coord_space": "image"` (the image's own CRS); the API converts
them to pixels.

`PUT /images/{id}/labels/{label}` marks an image complete for a label (every
object of that label is outlined; refused while proposals of it remain).
`GET /images/{id}/labels` lists labels on an image with counts and
completeness, `GET /labels` lists every label, and `POST /labels/rename`
renames or merges a label everywhere or on one image.

`/areas` marks a region where every object of a label is outlined, then
moves it through review (`submit`, `approve`, `return` with a note,
`reopen`). Only approved areas are complete enough to train on.

`GET /annotations/geojson?image_id=…` returns one image's annotations as a
GeoJSON FeatureCollection in WGS84 lon/lat (for web maps), or in the image's
own CRS with `crs=image`. Each feature's `id` is its `annotation_id`.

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

To train on the SLURM cluster instead (VPN required), see
[docs/finetune-slurm.md](docs/finetune-slurm.md).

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
