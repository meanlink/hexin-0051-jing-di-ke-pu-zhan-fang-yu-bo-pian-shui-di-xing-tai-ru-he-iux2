"""Versioned reference outline libraries for a fixed observation station.

Every manual anchor or reference-stock capture can change the propagation
library.  Each distinct library content gets an immutable, monotonically
numbered reference version so that diagnoses and sealed teaching boxes can be
tied back to the exact outlines they were judged against.
"""
from hashlib import sha256
import json

from core.errors import DomainError
from domain.slides import station

VERSION_ACTOR = "system"


def snapshot(conn, station_code: str) -> list[dict]:
    """Full reference library: every full frame on reference-stock slides."""
    return conn.execute(
        """SELECT o.frame_ref,o.slide_code,o.mount_mark,o.spread_mm,o.aspect_ratio,
                  o.roundness,o.clipped,a.morphology
           FROM droplet_observations o
           JOIN teaching_slides s ON s.code = o.slide_code
           LEFT JOIN silhouette_anchors a USING (frame_ref)
           WHERE s.reference_stock AND s.station_code = %s AND NOT o.clipped
           ORDER BY (a.morphology IS NULL), o.frame_ref""",
        (station_code,),
    ).fetchall()


def digest_for(library: list[dict]) -> str:
    payload = [
        {
            "frame_ref": row["frame_ref"],
            "morphology": row["morphology"],
            "spread_mm": str(row["spread_mm"]),
            "aspect_ratio": str(row["aspect_ratio"]),
            "roundness": str(row["roundness"]),
        }
        for row in library
    ]
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def latest(conn, station_code: str, lock: bool = False):
    query = (
        "SELECT * FROM reference_versions WHERE station_code=%s "
        "ORDER BY version DESC LIMIT 1"
    )
    return conn.execute(query + (" FOR UPDATE" if lock else ""), (station_code,)).fetchone()


def get(conn, version_id: int):
    row = conn.execute(
        "SELECT * FROM reference_versions WHERE id=%s", (version_id,)
    ).fetchone()
    if row is None:
        raise DomainError(404, "Reference version not found")
    return row


def ensure_version(conn, station_code: str, actor: str = VERSION_ACTOR):
    """Return the current reference version, creating one if the library changed.

    The station row is locked first so concurrent reference supplementation and
    box witnessing serialise here; the transaction that commits first freezes
    the version that later transactions see.
    """
    station(conn, station_code, lock=True)
    library = snapshot(conn, station_code)
    digest = digest_for(library)
    current = latest(conn, station_code, lock=True)
    if current is not None and current["library_digest"] == digest:
        return current
    anchor_count = sum(row["morphology"] is not None for row in library)
    next_version = 1 if current is None else current["version"] + 1
    return conn.execute(
        """INSERT INTO reference_versions
           (station_code,version,library_digest,anchor_count,unmarked_count,created_by)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
        (station_code, next_version, digest, anchor_count,
         len(library) - anchor_count, actor),
    ).fetchone()
