-- Versioned reference libraries, leave-one-unmarked-contour-out stability
-- checks, and box-level sealing of the reference version used at witness time.

CREATE TABLE reference_versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    station_code text NOT NULL REFERENCES observation_stations(code),
    version integer NOT NULL CHECK (version >= 1),
    library_digest char(64) NOT NULL,
    anchor_count smallint NOT NULL CHECK (anchor_count >= 0),
    unmarked_count smallint NOT NULL CHECK (unmarked_count >= 0),
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (station_code, version),
    UNIQUE (station_code, library_digest)
);

CREATE TABLE slide_evaluations (
    frame_ref text NOT NULL REFERENCES droplet_observations(frame_ref),
    reference_version_id bigint NOT NULL REFERENCES reference_versions(id),
    morphology text NOT NULL CHECK (morphology IN ('bead','film','split','recapture','uncertain')),
    probabilities jsonb NOT NULL,
    confidence numeric(7,6) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    stable boolean NOT NULL,
    destabilizing_contours jsonb NOT NULL DEFAULT '[]'::jsonb,
    anchor_count smallint NOT NULL CHECK (anchor_count >= 0),
    unmarked_count smallint NOT NULL CHECK (unmarked_count >= 0),
    feature_digest char(64) NOT NULL,
    evaluated_by text NOT NULL,
    evaluated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (frame_ref, reference_version_id)
);
CREATE INDEX slide_evaluations_version ON slide_evaluations(reference_version_id);

ALTER TABLE slide_findings
    ADD COLUMN reference_version_id bigint REFERENCES reference_versions(id),
    ADD COLUMN stable boolean NOT NULL DEFAULT false,
    ADD COLUMN destabilizing_contours jsonb NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE archived_slides
    ADD COLUMN reference_version_id bigint REFERENCES reference_versions(id);

ALTER TABLE morphology_boxes
    ADD COLUMN reference_version_id bigint REFERENCES reference_versions(id);

ALTER TABLE morphology_slots
    ADD COLUMN reference_version_id bigint REFERENCES reference_versions(id);
