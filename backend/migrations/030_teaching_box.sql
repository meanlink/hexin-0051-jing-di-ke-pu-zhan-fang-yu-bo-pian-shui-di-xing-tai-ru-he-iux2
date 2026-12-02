CREATE TABLE morphology_boxes (
    code text PRIMARY KEY,
    station_code text NOT NULL REFERENCES observation_stations(code),
    example_shape text NOT NULL CHECK (example_shape IN ('bead','film','split')),
    contrast_shape text NOT NULL CHECK (contrast_shape IN ('bead','film','split')),
    witnessed_by text REFERENCES users(username),
    CHECK (example_shape <> contrast_shape)
);
CREATE TABLE morphology_slots (
    box_code text NOT NULL REFERENCES morphology_boxes(code),
    slot text NOT NULL CHECK (slot IN ('target','contrast')),
    slide_code text NOT NULL UNIQUE,
    frame_ref text NOT NULL,
    inserted_by text NOT NULL REFERENCES users(username),
    PRIMARY KEY (box_code,slot),
    FOREIGN KEY (slide_code,frame_ref) REFERENCES archived_slides(slide_code,frame_ref)
);
