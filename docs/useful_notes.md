# Useful notes

Background for planning. Timestamps refer to the "CEO & AI (Internal)"
meeting on 2026-08-13 (Karen Dyson, Chris Brooks, Arif Syraj).

## Terms

- **Outline / polygon**: the shape drawn around an object, stored as a list
  of corner points. This is what the app saves and what CEO users would edit.
- **Mask**: the model's raw answer, a grid saying "these pixels are the
  object". The backend turns every mask into an outline.
- **Label**: the name of what an outline contains, for example "field".
- **GeoTIFF**: an image file that also records where on Earth it is.
- **Overlap score (IoU)**: how well two outlines agree. The area they share
  divided by the total area either covers. 1 = identical, 0 = no overlap.
- **Fine-tuning**: teaching SAM-3 with our own examples.
- **Adapter (LoRA)**: a small add-on to SAM-3 that is the only part trained.
  The original model is never changed, and the adapter can be switched off.

## Integration options and the samgeo QGIS plugin

**Meeting (00:16:04 to 00:17:40):** Karen listed ways this could connect to
CEO: build it into CEO's web interface, show it as an overlay or a second
screen (like CEO's GeoDash, 00:21:13), or build a QGIS plugin that talks to
CEO's back end so people can use QGIS tools and still push results into CEO.
Her criteria: sustainable, doesn't crash the browser (her Colorado layer of
~60,000 polygons lags), affordable, and respects imagery licenses. Nothing
was decided.

**What exists now:** samgeo ships a QGIS plugin (MIT license,
`segment-geospatial/qgis-samgeo-plugin`). It runs SAM-3 inside QGIS for
clicks, boxes and text prompts, and saves results as files. It does not save
to a database or keep the model's version next to the human's fix.

**Could it feed this service?** Yes, two ways:

1. **Push button (smaller):** a small QGIS add-on that sends finished
   outlines to this service's API. Simple, but the model's original outline
   is lost unless it is sent before the person edits it.
2. **Use this service as the engine (bigger):** a QGIS plugin whose click
   tool calls this service instead of running SAM-3 locally. Every proposal
   and every fix is then saved, exactly as in the web app. Writing a small
   new plugin for this is likely easier than changing samgeo's (one
   ~3,600-line file).

Worth doing only if CEO chooses the QGIS route.

## From a point + label to training data

**What SAM-3 needs to learn:** images plus complete outlines with labels.
"Complete" means every object of that label inside the training area is
outlined. A missed field teaches the model "this is not a field".

**What CEO users usually have:** points with answers. CEO users look at a
location and answer questions, for example "What is the land cover here?"
-> "Cropland". That is a point and a label, not an outline (00:07:28: Karen
expects points may be "the thing users have the fastest access to").

**Turning points into training data:**

1. Get a point + label (clicked in the app, or imported from a CEO export).
2. SAM-3 uses the point as a click and returns a mask.
3. The backend turns the mask into an outline (polygon).
4. The user edits the outline until it is right, then accepts it.
5. The model's original and the user's final outline are both saved, with
   who, when, which image and which method.
6. When an area is complete (every object of that label outlined) and a
   reviewer approves it, it becomes training data.
7. Fine-tuning learns from those areas, so step 2 gets better next time.

**How CEO stores data:** project (area + survey questions) -> plots (places
to inspect, usually a point with a small circle or square) -> samples
(points in a plot, or user-drawn shapes if allowed) -> answers (per sample,
per user, plus which imagery was showing). All in longitude/latitude.
Exported as CSV tables and shapefiles. This is GIS data (location +
attributes), but CEO does not store imagery: it streams map tiles from
providers (Bing, Planet, Mapbox, Google Earth Engine, map servers).

**What that means for this service:**

- We fetch imagery ourselves (for example Sentinel-2,
  `scripts/download_sentinel2.py`). Labels made on commercial imagery may not
  match free imagery in date or detail.
- CEO uses lon/lat; our outlines are stored in each image's own map
  projection. The service already converts between them.
- CEO data belongs to institutions; our records need an institution field
  to keep the same rule.
- CEO's map is OpenLayers + React, the same as our new UI.
- No CEO developer work is needed to start: project admins can already
  export CSV and shapefiles, and those can be imported. CEO's help is needed
  only for real integration (login, showing our tool inside CEO, imagery).

## Validation

**Meeting:** Chris (00:07:28) wanted to know "it gets 78% right", against
outlines people drew. Karen (00:08:50) meant correcting results: "this
little bit here is actually this other thing". CEO's own docs use
"validation" for accuracy assessment of a map with human-checked points, and
"QA/QC" for having several people or an expert check the same plot.

Three ways to measure, from cheapest to most rigorous:

1. **Edit amount (free, ongoing):** compare each model outline with the
   user's final version. Little editing means the model is doing well.
   Limits: it only covers objects the model proposed (not ones it missed),
   people tend to accept "good enough" when shown a starting outline, and
   people edit differently.
2. **Accuracy report:** set aside reviewed, complete areas. Run the model on
   them and compare with the human outlines: overlap score, share of real
   objects found, share of model outlines that are real.
3. **Click test, before vs after fine-tuning:** for each set-aside outline,
   give its original point + label to plain SAM-3 and to fine-tuned SAM-3.
   Compare both results with the human outline. Where two people outlined
   the same object, their agreement shows the best score to expect. A
   fine-tuned model counts as "better" only if it wins this test. The
   current `seg-finetune evaluate` tests text prompts only; the click test
   needs adding.

## Fine-tuning

**How SAM-3 is built (simplified):** one shared "image reader" looks at the
picture, and two "answer parts" use what it saw:

- **Find-by-name part:** "find every field". Used by text search and find
  similar.
- **Click part:** "outline what I clicked". Click -> mask -> the backend
  traces the mask's edge -> polygon.

**Will fine-tuning improve clicks?** Only if training exercises the click
part. Meta's training code trains the find-by-name part only, and our setup
keeps the image reader unchanged (cheaper and safer). So text search and
find similar should improve; clicks probably will not. Two ways to also
improve clicks, to decide after the first run's measurements:

1. Let training also adjust the image reader. Both parts benefit, but it
   needs more GPU memory and is riskier.
2. Add click-style training: from each saved outline, pick points inside it
   as pretend clicks and train the click part to reproduce the outline. This
   is the usual way SAM-1/SAM-2 are fine-tuned; it is custom work.

**Steps:**

1. **Collect:** people accept or fix outlines; reviewers approve complete
   areas.
2. **Export:** cut large images into tiles of about 1000 x 1000 pixels
   (training shrinks bigger images, losing detail), clip outlines to each
   tile, and write them in COCO format (a standard layout for images +
   outlines + labels that Meta's training code reads). Split tiles into
   training (learned from), validation (checked during training) and test
   (kept hidden for the final grade), keeping one scene in one group only.
3. **Train:** Meta's training program with our adapter, on a local GPU or
   the SLURM cluster. Takes hours.
4. **Extract:** pull the small adapter out of the training output.
5. **Evaluate:** run the tests in "Validation" on the hidden test tiles.
6. **Publish:** upload the adapter to Hugging Face and set it in
   `config/settings.yaml`. Keep it only if it beat plain SAM-3.

**Data for a first run:**

- One label.
- About 100 training tiles (~1000 x 1000 px) plus 20 to 30 test tiles. Meta's
  examples use 10 images per label (their small-data benchmark) and 100
  images (their fine-tuning example).
- Every object of that label outlined in each tile.
- A mix of easy and hard tiles, and some with none of the label.
- From the imagery you will actually use (Sentinel-2 for now).

**Proof-of-concept labels (Sentinel-2, 10 m pixels):**

1. **field** (agricultural field): the core of the wishlist and of Karen's
   rural use case (00:13:50).
2. **water body** (pond, lake, reservoir): clear at 10 m, a good sanity
   check. It also tests vocabulary (Karen's pond vs lake example, 00:46:22).
3. **forest patch**: forest is CEO's most common topic in its docs.
4. **built-up area** (village, town): Karen's "houses along the road"
   pattern (00:13:50).

Start with **field** only. Buildings, cars and roads are too small or thin
at 10 m; leave them for sharper imagery.

## Imagery

Sentinel-2 is free, global, 10 m per pixel, with a new image about every 5
days. `scripts/download_sentinel2.py` fetches small true-color areas from the
public Earth Search catalog (no account). Current presets:

| Preset | Place | Why |
|---|---|---|
| `mekong-rice` | Mekong Delta, Vietnam | Long, narrow rice fields along canals |
| `thailand-rice` | Central Thailand | Small rice fields |
| `rondonia-lots` | Rondônia, Brazil | Long farm lots off roads, lake, forest |
| `iowa-fields` | Iowa, USA | Large regular fields, the easy comparison |

Each area also has a town, water and some forest, so all four
proof-of-concept labels appear.

**First observation (2026-10-01, Mekong scene, plain SAM-3):** finding by
name works for "water" and "river" but returns nothing for "field" or
"building", on the whole scene or inside a box. Outlining by box or click
does work on fields. So at 10 m, use Box (no Look for) for fields; naming
them is a fine-tuning target.

**Find similar with an example (2026-10-14, Iowa scene, plain SAM-3):** with
SAM-3's default 0.5 cut-off, an example field returned only itself (score
0.96); the other fields score 0.3 to 0.5. At a 0.3 cut-off the example alone
found 26 matches, the example plus "field" 23, the example plus "irrigated
farmland" none. Unusual names lower the scores, so the map UI searches by
example only unless asked to add the name.

Meeting context: Karen wants to know whether SAM-3 can find fields in
Sentinel imagery, for rural Southeast Asia and Brazil where fields are long
and narrow (00:12:31 to 00:14:58). Chris suggested making images sharper with
an AI upscaler (00:14:58); that needs a lot of compute, so it is parked.

## Superpixels (later)

**Meeting (00:08:50 to 00:11:28, 00:14:58 to 00:16:04):** for the Colorado
project, Karen wants to take one SAM "blob" plus the small neighboring
pieces around it and say "these belong, these don't". She showed a Colorado
layer (cars, sidewalks, buildings) where a tree and its shadow over a
driveway come out as several pieces. She called them "superpixels that SAM
3 creates".

**What they are:** small patches of neighboring, similar-looking pixels whose
edges follow edges in the image. They are made by an algorithm run over the
image (for example SLIC, or SNIC in Google Earth Engine), not drawn by
people, and saved as a layer of small polygons. SAM-3 does not make them; it
makes object outlines. The Colorado repo uses a ready-made "superpixels"
layer and does not say who made it.

**How it could work here:**

1. The user selects an outline.
2. The area around it (plus a margin) is cut into superpixels (SLIC; the
   library is already installed).
3. The map shows them; pieces mostly inside the outline are "in".
4. The user clicks pieces to switch them in or out.
5. Save: the outline becomes the merged "in" pieces, lightly smoothed, and
   is saved as a human correction recording that superpixel editing was used.

A variant needs no clicking: **snap SAM's outline to superpixels** by keeping
the pieces mostly inside SAM's outline, so the edge follows real edges in the
image instead of pixel steps. Feeding superpixels *into* SAM is not useful:
SAM only takes points, boxes and its own rough-mask format, and a box prompt
already limits where it looks.

One outline at a time, to avoid the lag Karen saw. About a week of work once
the map UI exists.

**Effect on fine-tuning:** none directly; training only sees final
outlines. Blocky piece edges could teach jagged boundaries, so smooth them
and record the method so those outlines can be filtered.

Until then, the simpler version: corrective clicks (add or remove an area)
and dragging corners in the new UI.

## Questions for Karen

1. **Where did the Colorado superpixel layer come from?** She described them
   as made by SAM-3 (00:08:50); they are not. Decides whether we generate
   pieces ourselves or import an existing layer.
2. **What came out of CEO's corrections discussion?** She said CEO's
   developers would discuss "how do we do corrections, not just for this but
   writ large" and report back (00:43:08).
3. **Which Jira project should we follow?** She said to ignore GitHub issues
   because CEO tracks work in Jira (00:42:06).
4. **Which places should the Sentinel test cover, and are there trusted field
   outlines to grade against?** She asked whether SAM-3 works on Sentinel
   for rural Southeast Asia and Brazil (00:12:31 to 00:14:58).
5. **Can CEO data be used for training?** Imagery rights and "downstream
   derivative products" were her main concern (00:12:31, 00:22:47). Outlines
   drawn on licensed imagery may count as derivatives, CEO data belongs to
   institutions (00:31:55), and CEO added a data license agreement in
   September 2026 (GitHub PR #1946).
6. **Is there an example project export with points and labels?** She
   expects points may be the quickest data users can give (00:07:28) and
   that data may come from elsewhere once CEO adds data features.
