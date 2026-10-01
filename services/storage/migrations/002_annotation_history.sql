-- Keep the model's original outline next to the human's final one, record how
-- the current outline was made, and store geometries with the image's real
-- SRID (0 for pixel-space PNGs) instead of PostGIS's default 4326.

-- EPSG code of an image's CRS ('EPSG:32648' -> 32648); 0 when the image has no
-- CRS (PNG) or a CRS that is not a plain EPSG code.
CREATE OR REPLACE FUNCTION image_srid(_image_id uuid) RETURNS integer AS $$
    SELECT COALESCE(
        (SELECT CASE WHEN crs ~ '^EPSG:[0-9]+$' THEN split_part(crs, ':', 2)::integer
                     ELSE 0 END
         FROM images WHERE image_id = _image_id),
        0)
$$ LANGUAGE sql STABLE;

ALTER TABLE annotations
    ADD COLUMN original_geom geometry(MultiPolygon),  -- the model's outline, never edited
    ADD COLUMN edit_method   TEXT CHECK (edit_method IN ('model', 'refine_click', 'vertex_edit', 'drawn')),
    ADD COLUMN edit_iou      REAL,                     -- overlap of original vs current, 0..1
    ADD COLUMN updated_at    TIMESTAMPTZ;

UPDATE annotations SET geom = ST_SetSRID(geom, image_srid(image_id)) WHERE geom IS NOT NULL;

-- Existing model rows: the current outline is still the original.
UPDATE annotations
SET original_geom = geom,
    edit_method = CASE WHEN prompt->>'prior_annotation_id' IS NOT NULL THEN 'refine_click'
                       ELSE 'model' END
WHERE source = 'model';
UPDATE annotations SET edit_method = 'drawn' WHERE source = 'human_new';
-- source = 'human_correction' rows were edited before originals were kept:
-- their original and edit method are unknown and stay NULL.
