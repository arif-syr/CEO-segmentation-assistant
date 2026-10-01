-- Which labels each image is complete for: every object of that label in the
-- image is outlined. Training for a label uses only images complete for it,
-- so a missed object is never taught as "not this label".
CREATE TABLE image_labels (
    image_id      UUID NOT NULL REFERENCES images(image_id) ON DELETE CASCADE,
    label         TEXT NOT NULL,
    complete      BOOLEAN NOT NULL DEFAULT FALSE,
    completed_at  TIMESTAMPTZ,
    PRIMARY KEY (image_id, label)
);
CREATE INDEX image_labels_label ON image_labels(label);
