from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.anchors import CLASSES
from domain.contours import frame
from domain.diagnosis import finding
from domain.slides import slide


class ArchiveForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    frame_ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")


def archive(conn, code, frame_ref, actor):
    item = slide(conn, code, lock=True)
    capture = frame(conn, frame_ref)
    if item["reference_stock"] or capture["slide_code"] != code:
        raise DomainError(409, "Archive must bind a teaching slide's own full fixed-position observation")
    if finding(conn, frame_ref)["morphology"] not in CLASSES:
        raise DomainError(409, "A clipped or uncertain frame cannot be archived as teaching evidence")
    return conn.execute(
        """INSERT INTO archived_slides (slide_code,frame_ref,indexed_by)
           VALUES (%s,%s,%s) RETURNING *""", (code, frame_ref, actor),
    ).fetchone()
