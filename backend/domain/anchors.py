from typing import Literal

from pydantic import BaseModel

from core.errors import DomainError
from domain.contours import frame
from domain.slides import slide
from domain.versioning import ensure_version, snapshot

Morphology = Literal["bead", "film", "split"]
CLASSES = ("bead", "film", "split")


class AnchorForm(BaseModel):
    morphology: Morphology


def annotate(conn, ref, form, actor):
    observation = frame(conn, ref, lock=True)
    if observation["clipped"] or not slide(conn, observation["slide_code"])["reference_stock"]:
        raise DomainError(409, "Only full reference-stock silhouettes can become manual anchors")
    anchor = conn.execute(
        """INSERT INTO silhouette_anchors (frame_ref,morphology,annotated_by)
           VALUES (%s,%s,%s) RETURNING *""", (ref, form.morphology, actor),
    ).fetchone()
    # A new anchor changes the reference library: freeze the next version in
    # the same transaction so concurrent witnessing sees a consistent library.
    ensure_version(conn, slide(conn, observation["slide_code"])["station_code"], actor)
    return anchor


def reference(conn, code):
    return snapshot(conn, code)
