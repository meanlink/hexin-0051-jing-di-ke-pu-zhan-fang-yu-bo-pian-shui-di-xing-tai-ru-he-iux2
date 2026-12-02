from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError


class SlideForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    station_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    tray_label: str = Field(min_length=3, max_length=50)
    reference_stock: bool = False


def station(conn, code, lock=False):
    query = "SELECT * FROM observation_stations WHERE code=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Fixed slide station not found")
    return row


def slide(conn, code, lock=False):
    query = "SELECT * FROM teaching_slides WHERE code=%s"
    row = conn.execute(query + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if row is None:
        raise DomainError(404, "Teaching slide not found")
    return row


def register(conn, form):
    station(conn, form.station_code)
    return conn.execute(
        """INSERT INTO teaching_slides (code,station_code,tray_label,reference_stock)
           VALUES (%(code)s,%(station_code)s,%(tray_label)s,%(reference_stock)s) RETURNING *""",
        form.model_dump(),
    ).fetchone()
