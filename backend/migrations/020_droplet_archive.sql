CREATE TABLE silhouette_anchors (
    frame_ref text PRIMARY KEY REFERENCES droplet_observations(frame_ref),
    morphology text NOT NULL CHECK (morphology IN ('bead','film','split')),
    annotated_by text NOT NULL
);
CREATE TABLE slide_findings (
    frame_ref text PRIMARY KEY REFERENCES droplet_observations(frame_ref),
    morphology text NOT NULL CHECK (morphology IN ('bead','film','split','recapture','uncertain')),
    probabilities jsonb NOT NULL,
    confidence numeric(7,6) NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    anchor_count smallint NOT NULL CHECK (anchor_count >= 0),
    unmarked_count smallint NOT NULL CHECK (unmarked_count >= 0),
    feature_digest char(64) NOT NULL
);
CREATE TABLE archived_slides (
    slide_code text PRIMARY KEY REFERENCES teaching_slides(code),
    frame_ref text NOT NULL UNIQUE REFERENCES slide_findings(frame_ref),
    indexed_by text NOT NULL REFERENCES users(username),
    FOREIGN KEY (frame_ref,slide_code) REFERENCES droplet_observations(frame_ref,slide_code),
    UNIQUE (slide_code,frame_ref)
);
