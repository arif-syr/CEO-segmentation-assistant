# CLAUDE.md

SAM-3 segmentation service for remote-sensing imagery, built for Collect
Earth Online (CEO). Users correct SAM-3's polygons; every proposal and
correction is saved to PostGIS and later used to fine-tune SAM-3 (LoRA).

## Read first

- `README.md`: what works, how to run, how to inspect data.
- `docs/architecture.md`: how the pieces fit, with file pointers.
- `docs/open-questions.md`: open questions (CEO labels, cluster) and known gaps.
- `docs/useful_notes.md`: background from the CEO meeting, training data,
  validation, superpixels, questions for CEO.
- `docs/finetune-slurm.md`: training on the SLURM cluster (VPN only).
- `docs/wishlist.md`: the original stakeholder ask.

CEO source: https://github.com/openforis/collect-earth-online. Check its
current `main` rather than trusting older notes about its schema.

## Conventions

- Reuse, don't rebuild: samgeo handles tiling, GeoTIFF/CRS and vectorizing;
  `vendor/sam3` (pinned, never edited except generated configs) handles
  training.
- Verify samgeo/sam3 APIs against the installed or vendored source before
  building on them.
- Every model proposal is saved as an annotation (`status='proposed'`)
  before a human reviews it. Rejected rows are kept.
- The API is the only writer to the database; the UI talks to the API over
  HTTP only.
- GeoTIFF is first-class. PNGs have `crs = NULL` and pixel-space polygons;
  never invent georeferencing.
- Fine-tuning is LoRA on a frozen backbone. An adapter is "better" only if
  `seg-finetune evaluate` shows it beats the base model on the held-out
  test split.
- Tunables go in `config/settings.yaml`; secrets and machine paths go in
  `.env`.

## Tests

```bash
.venv/bin/python -m pytest services   # no GPU, network, weights or DB needed
```
