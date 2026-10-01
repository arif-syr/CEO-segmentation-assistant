-- Where each image came from: who supplied it, when it was captured, under
-- what license, and the provider's own id for it (e.g. a Sentinel-2 scene id).
ALTER TABLE images
    ADD COLUMN provider    TEXT,
    ADD COLUMN acquired_at DATE,
    ADD COLUMN license     TEXT,
    ADD COLUMN source_ref  TEXT;
