-- Schema v1 — BUILD_PROMPT.md §3, with two additions:
--   * annotations.logits_uri: path to the saved low-res (C×256×256) logits
--     from predict_inst(), reloaded as mask_input for prior_annotation_id
--     refinement. Without persisting these, the "use old masks to make new,
--     better ones" loop cannot work across requests.
--   * jobs: async /segment/tiled jobs, persisted so a poll URL stays valid
--     across API restarts.
--
-- Files in this directory run in filename order on the *first* boot of an
-- empty Postgres data dir. Later schema changes go in 002_*.sql etc. and must
-- also be applied manually (or via a migration tool) to existing databases.

CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE images (
    image_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_uri      TEXT NOT NULL,           -- local path or object-store URI
    kind            TEXT NOT NULL CHECK (kind IN ('geotiff', 'png')),
    crs             TEXT,                    -- e.g. 'EPSG:4326'; NULL if ungeoreferenced (PNG case).
                                             -- Never fabricated: kind='png' implies crs IS NULL.
    width           INTEGER,
    height          INTEGER,
    checksum        TEXT,
    created_at      TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT png_has_no_crs CHECK (kind <> 'png' OR crs IS NULL)
);

CREATE TABLE annotations (
    annotation_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    image_id        UUID NOT NULL REFERENCES images(image_id) ON DELETE CASCADE,
    -- In the image CRS if georeferenced, else pixel-space and CRS-less.
    -- SRID 0 is used for pixel-space geometries; consumers must check
    -- images.crs before treating coordinates as real-world.
    geom            geometry(MultiPolygon),
    label           TEXT NOT NULL,             -- e.g. 'field', 'forest'
    source          TEXT NOT NULL CHECK (source IN ('model', 'human_correction', 'human_new')),
    -- {type: point|box|text|exemplar|mask, value: ..., backend: ..., model: ...}
    prompt          JSONB,
    score           REAL,
    mask_raster_uri TEXT,                      -- optional georeferenced mask raster, if kept
    logits_uri      TEXT,                      -- saved predict_inst() logits (.npy) for mask-prompt refinement
    status          TEXT NOT NULL CHECK (status IN ('proposed', 'accepted', 'rejected')) DEFAULT 'proposed',
    split           TEXT CHECK (split IN ('train', 'val', 'test', 'unassigned')) DEFAULT 'unassigned',
    created_by      TEXT,
    created_at      TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX annotations_image_id ON annotations(image_id);
CREATE INDEX annotations_geom_gist ON annotations USING GIST(geom);
CREATE INDEX annotations_status ON annotations(status);

CREATE TABLE training_runs (
    run_id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at        TIMESTAMPTZ DEFAULT now(),
    finished_at       TIMESTAMPTZ,
    status            TEXT CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    backend           TEXT CHECK (backend IN ('local', 'slurm')),
    hf_checkpoint_ref TEXT,                    -- HF Hub repo/revision this run produced
    dataset_snapshot  JSONB,                   -- annotation IDs / split counts that went in
    metrics           JSONB                    -- final eval metrics (incl. base-vs-adapter held-out IoU)
);

-- Async segmentation jobs (/segment/tiled). Kept separate from training_runs:
-- these are inference sweeps, not fine-tunes.
CREATE TABLE jobs (
    job_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    kind         TEXT NOT NULL CHECK (kind IN ('tiled_segmentation')),
    image_id     UUID REFERENCES images(image_id) ON DELETE SET NULL,
    params       JSONB NOT NULL,               -- request payload (text prompt, tile_size, overlap, ...)
    status       TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')) DEFAULT 'queued',
    result       JSONB,                        -- on success: output raster/vector URIs, annotation ids
    error        TEXT,
    created_at   TIMESTAMPTZ DEFAULT now(),
    started_at   TIMESTAMPTZ,
    finished_at  TIMESTAMPTZ
);
CREATE INDEX jobs_status ON jobs(status);
