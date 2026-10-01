# Open questions and known gaps

## A. Using Collect Earth Online (CEO) labels for training

Checked against `openforis/collect-earth-online` `main` as of 2026-10-01
(schema `src/sql/tables/all.sql`, `src/sql/functions/plots.sql`). No CEO
GitHub issue or PR mentions segmentation; CEO tracks its work in Jira,
not GitHub issues. Background: [useful_notes.md](useful_notes.md).

**What CEO has:**

- Data model: `projects → plots → samples → sample_values`.
- Projects with `allow_drawn_samples = true` let users draw samples as
  points, lines or polygons. The drawn geometry is in `samples.sample_geom`
  (EPSG:4326). `plots.plot_geom` is the plot shape (circle, square, or an
  uploaded shapefile/GeoJSON shape).
- The class label is in `sample_values.saved_answers` (JSON survey answers,
  one row per sample per user). `sample_values.imagery_rid` points to the
  `imagery` row the user labeled on.
- `imagery.source_config` describes an imagery *provider* (for example a GEE,
  Planet or XYZ source), not a stored image file.
- CEO's project export writes sample shapes as shapefiles split by geometry
  type (`get_sample_shapes_points|lines|polygons|multipolygons(project_id)`,
  used by `generators/external_file.clj`). These shapefiles hold ids and
  geometry only; answers come from the separate sample data export and join
  on plot and sample id.

**Still open:**

1. Which real projects have drawn polygon samples for fields or land cover,
   and how many are there?
2. How do survey answers map to class labels (question and answer ids in
   `saved_answers`)?
3. Can the pixels be fetched again? Training needs the image each polygon was
   drawn on, at the date it was drawn. `source_config` plus the imagery
   attributes may be enough to request it again, but this has to be checked
   for each provider.
4. Access: a database dump, the CEO export files, or an API?
5. Data rights: CEO is adding a data license agreement (PR #1946). Confirm
   that its terms allow using the labels to train a model.

**Where it plugs in:** a CEO adapter implements `DatasetSource`
(`services/finetune/finetune/dataset_source.py`). The COCO export and
everything after it stay the same.

## B. Remote fine-tuning compute

A SLURM cluster is available, reachable only over VPN. `SlurmBackend` is
built (see [finetune-slurm.md](finetune-slurm.md)) but not yet pointed at
the cluster. Still needed: host alias, partition, account and QoS, GPU type,
walltime limit, whether compute nodes have internet, and a shared path for
`SLURM_REMOTE_ROOT`.

## Known gaps

- **Plain clicks downsample large images.** A click without a box loads the
  whole image into SAM-3, which resizes it to about 1024 px. Box prompts
  avoid this (SAM sees a full-resolution cut-out); clicks could get the same
  treatment with an automatic window around the click.
- **Tiled sweeps have no scores.** samgeo's tiled output is a raster of
  instance ids, so swept annotations have `score = NULL`.
- **Training export ignores labeled areas and shrinks scenes.** It exports
  every accepted outline with its whole image, which training resizes to
  about 1000 px. It should export only approved areas, cut into tiles.
- **No training run yet.** There isn't enough accepted data for a meaningful
  first run. `LocalBackend`, `extract`, `evaluate` and `publish` have only
  been unit-tested.
- **Checkpoint filename** (`checkpoints/checkpoint.pt`) needs confirming on
  the first real run.
