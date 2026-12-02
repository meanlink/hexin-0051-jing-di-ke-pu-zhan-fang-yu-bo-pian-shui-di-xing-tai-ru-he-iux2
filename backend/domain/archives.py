from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.anchors import CLASSES
from domain.contours import frame
from domain.diagnosis import evaluation, finding
from domain.slides import slide
from domain.versioning import ensure_version


class ArchiveForm(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    frame_ref: str = Field(pattern=r"^[A-Z][A-Z0-9-]{2,29}$")


def archive(conn, code, frame_ref, actor):
    item = slide(conn, code, lock=True)
    capture = frame(conn, frame_ref)
    if item["reference_stock"] or capture["slide_code"] != code:
        raise DomainError(409, "Archive must bind a teaching slide's own full fixed-position observation")
    record = finding(conn, frame_ref)
    if record["morphology"] not in CLASSES:
        raise DomainError(409, "A clipped or uncertain frame cannot be archived as teaching evidence")
    # 收片：全量判形与逐条遮蔽未标轮廓的重判都须保持同一形态并越过原置信门槛。
    version = ensure_version(conn, item["station_code"], actor)
    verdict = evaluation(conn, frame_ref, version["id"])
    if verdict is None:
        raise DomainError(409, "Frame has not been judged against the current reference version")
    if not verdict["stable"]:
        raise DomainError(
            409,
            "Frame fails the leave-one-contour-out stability gate: "
            f"{len(verdict['destabilizing_contours'])} unlabelled outline(s) overturn the verdict",
        )
    return conn.execute(
        """INSERT INTO archived_slides (slide_code,frame_ref,indexed_by,reference_version_id)
           VALUES (%s,%s,%s,%s) RETURNING *""",
        (code, frame_ref, actor, version["id"]),
    ).fetchone()
