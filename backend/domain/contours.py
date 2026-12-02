from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.slides import slide, station
from domain.versioning import ensure_version


class ContourForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    frame_ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")
    mount_mark: str = Field(min_length=3, max_length=35)
    spread_mm: Decimal = Field(ge=0.1, le=20, decimal_places=3)
    aspect_ratio: Decimal = Field(ge=1, le=10, decimal_places=3)
    roundness: Decimal = Field(ge=0, le=1, decimal_places=3)
    clipped: bool = False


def frame(conn, ref, lock=False):
    sql = "SELECT * FROM droplet_observations WHERE frame_ref=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Slide silhouette frame not found")
    return row


def archive_status(conn, code):
    return conn.execute("SELECT * FROM archived_slides WHERE slide_code=%s", (code,)).fetchone()


def read_frames(conn, code):
    return conn.execute(
        "SELECT * FROM droplet_observations WHERE slide_code=%s ORDER BY frame_ref", (code,),
    ).fetchall()


def observe(conn, code, form, actor):
    source = slide(conn, code, lock=True)
    fixture = station(conn, source["station_code"])
    if form.mount_mark != fixture["fixed_mark"]:
        raise DomainError(409, "Capture must use the station's fixed observation mark")
    if archive_status(conn, code):
        raise DomainError(409, "Archived slides have frozen physical evidence")
    if len(read_frames(conn, code)) >= 24:
        raise DomainError(409, "A teaching slide carries at most 24 observations")
    row = conn.execute(
        """INSERT INTO droplet_observations
           (frame_ref,slide_code,mount_mark,spread_mm,aspect_ratio,roundness,clipped,captured_by)
           VALUES (%(frame_ref)s,%(slide)s,%(mount_mark)s,%(spread_mm)s,%(aspect_ratio)s,
                   %(roundness)s,%(clipped)s,%(actor)s) RETURNING *""",
        {**form.model_dump(), "slide": code, "actor": actor},
    ).fetchone()
    if source["reference_stock"] and not form.clipped:
        # A new reference outline extends the library and starts a new version.
        ensure_version(conn, source["station_code"], actor)
    return row
