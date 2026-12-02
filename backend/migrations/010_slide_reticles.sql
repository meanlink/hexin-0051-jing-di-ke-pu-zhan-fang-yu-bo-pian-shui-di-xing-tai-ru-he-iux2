CREATE TABLE observation_stations (
    code text PRIMARY KEY,
    fixture text NOT NULL,
    fixed_mark text NOT NULL
);
CREATE TABLE teaching_slides (
    code text PRIMARY KEY,
    station_code text NOT NULL REFERENCES observation_stations(code),
    tray_label text NOT NULL,
    reference_stock boolean NOT NULL DEFAULT false,
    UNIQUE (code,station_code)
);
CREATE TABLE droplet_observations (
    frame_ref text PRIMARY KEY,
    slide_code text NOT NULL REFERENCES teaching_slides(code),
    mount_mark text NOT NULL,
    spread_mm numeric(5,3) NOT NULL CHECK (spread_mm BETWEEN 0.1 AND 20),
    aspect_ratio numeric(5,3) NOT NULL CHECK (aspect_ratio BETWEEN 1 AND 10),
    roundness numeric(4,3) NOT NULL CHECK (roundness BETWEEN 0 AND 1),
    clipped boolean NOT NULL,
    captured_by text NOT NULL,
    UNIQUE (frame_ref,slide_code)
);
