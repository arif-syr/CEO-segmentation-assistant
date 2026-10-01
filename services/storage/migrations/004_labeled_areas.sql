-- A labeled area is a region of one image where someone declares that every
-- object of `label` is outlined. Only approved areas become training data.
CREATE TABLE labeled_areas (
    area_id       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    image_id      UUID NOT NULL REFERENCES images(image_id) ON DELETE CASCADE,
    geom          geometry(Polygon) NOT NULL,   -- image CRS (SRID set), pixels for PNG
    label         TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft', 'submitted', 'approved', 'returned')),
    note          TEXT,                         -- reviewer's reason when returned
    created_at    TIMESTAMPTZ DEFAULT now(),
    submitted_at  TIMESTAMPTZ,
    reviewed_at   TIMESTAMPTZ
);
CREATE INDEX labeled_areas_image_id ON labeled_areas(image_id);
CREATE INDEX labeled_areas_geom_gist ON labeled_areas USING GIST(geom);
