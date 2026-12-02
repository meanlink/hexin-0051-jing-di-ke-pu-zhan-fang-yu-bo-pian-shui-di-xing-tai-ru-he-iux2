from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.anchors import Morphology
from domain.contours import archive_status
from domain.diagnosis import finding
from domain.slides import slide, station


class BoxForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    station_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")
    example_shape: Morphology
    contrast_shape: Morphology


class SlotForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    slot: Literal["target", "contrast"]
    slide_code: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,24}$")


def teaching_box(conn, code, lock=False):
    query = "SELECT * FROM morphology_boxes WHERE code=%s"
    item = conn.execute(query + (" FOR UPDATE" if lock else ""), (code,)).fetchone()
    if item is None:
        raise DomainError(404, "Morphology teaching box not found")
    return item


def create(conn, form):
    station(conn, form.station_code)
    if form.example_shape == form.contrast_shape:
        raise DomainError(409, "A teaching pair needs distinguishable example and contrast morphologies")
    return conn.execute(
        """INSERT INTO morphology_boxes (code,station_code,example_shape,contrast_shape)
           VALUES (%(code)s,%(station_code)s,%(example_shape)s,%(contrast_shape)s) RETURNING *""",
        form.model_dump(),
    ).fetchone()


def insert(conn, code, form, actor):
    item = teaching_box(conn, code, lock=True)
    if item["witnessed_by"]:
        raise DomainError(409, "Witnessed teaching boxes are sealed")
    source = slide(conn, form.slide_code, lock=True)
    record = archive_status(conn, source["code"])
    if not record or source["station_code"] != item["station_code"]:
        raise DomainError(409, "Both box slides need archived evidence from the same fixed station")
    expected = item["example_shape" if form.slot == "target" else "contrast_shape"]
    if finding(conn, record["frame_ref"])["morphology"] != expected:
        raise DomainError(409, "Archived slide morphology does not match this contrast slot")
    return conn.execute(
        """INSERT INTO morphology_slots (box_code,slot,slide_code,frame_ref,inserted_by)
           VALUES (%s,%s,%s,%s,%s) RETURNING *""",
        (code, form.slot, source["code"], record["frame_ref"], actor),
    ).fetchone()


def contents(conn, code):
    item = teaching_box(conn, code)
    slots = conn.execute(
        """SELECT s.*,f.morphology,f.confidence,o.mount_mark
           FROM morphology_slots s JOIN slide_findings f USING (frame_ref)
           JOIN droplet_observations o USING (frame_ref) WHERE s.box_code=%s ORDER BY s.slot DESC""",
        (code,),
    ).fetchall()
    return {**item, "slides": slots}


def witness(conn, code, actor):
    row = teaching_box(conn, code, lock=True)
    if len(contents(conn, code)["slides"]) != 2:
        raise DomainError(409, "Witness both original evidence frames before releasing the pair")
    if not row["witnessed_by"]:
        conn.execute("UPDATE morphology_boxes SET witnessed_by=%s WHERE code=%s", (actor, code))
    return contents(conn, code)
