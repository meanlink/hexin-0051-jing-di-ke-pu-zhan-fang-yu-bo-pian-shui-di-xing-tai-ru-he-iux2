from decimal import Decimal as D

from domain.versioning import ensure_version


def seed(conn):
    conn.execute(
        """INSERT INTO observation_stations(code,fixture,fixed_mark)
           VALUES ('STAGE-GL7','Exhibit fixed 4x grid','RETICLE-2') ON CONFLICT (code) DO NOTHING""",
    )
    conn.execute(
        """INSERT INTO morphology_boxes (code,station_code,example_shape,contrast_shape)
           VALUES ('BOX-PAIR7','STAGE-GL7','split','bead') ON CONFLICT (code) DO NOTHING""",
    )
    batches = [
        ("bead", D("2.0"), D("1.10"), D("0.92")),
        ("film", D("8.0"), D("2.4"), D("0.48")),
        ("split", D("5.1"), D("4.60"), D("0.20")),
    ]
    with conn.cursor() as cursor:
        cursor.executemany(
            """INSERT INTO teaching_slides (code,station_code,tray_label,reference_stock)
               VALUES (%s,'STAGE-GL7',%s,%s) ON CONFLICT (code) DO NOTHING""",
            [("REF-GL7", "Outline library", True), ("SLIDE-D6", "Split demonstration tray", False),
             ("SLIDE-A8", "Bead demonstration tray", False)],
        )
        for kind, width, aspect, circularity in batches:
            for index in range(3):
                name = f"LIB-{kind.upper()}-{index+1}"
                cursor.execute(
                    """INSERT INTO droplet_observations
                       (frame_ref,slide_code,mount_mark,spread_mm,aspect_ratio,roundness,clipped,captured_by)
                       VALUES (%s,'REF-GL7','RETICLE-2',%s,%s,%s,false,'fixture')
                       ON CONFLICT (frame_ref) DO NOTHING""",
                    (name, width + D("0.10") * index, aspect + D("0.03") * index,
                     circularity - D("0.01") * index),
                )
                if index < 2:
                    cursor.execute(
                        """INSERT INTO silhouette_anchors (frame_ref,morphology,annotated_by)
                           VALUES (%s,%s,'curator-fixture') ON CONFLICT (frame_ref) DO NOTHING""",
                        (name, kind),
                    )
    # Freeze the seeded library as reference version 1.
    ensure_version(conn, "STAGE-GL7", "curator-fixture")
