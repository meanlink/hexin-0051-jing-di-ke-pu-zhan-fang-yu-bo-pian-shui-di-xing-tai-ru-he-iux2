from typing import Literal

from pydantic import BaseModel

from core.errors import DomainError
from domain.contours import frame
from domain.slides import slide

Morphology = Literal["bead", "film", "split"]
CLASSES = ("bead", "film", "split")


class AnchorForm(BaseModel):
    morphology: Morphology


def annotate(conn, ref, form, actor):
    observation = frame(conn, ref, lock=True)
    if observation["clipped"] or not slide(conn, observation["slide_code"])["reference_stock"]:
        raise DomainError(409, "Only full reference-stock silhouettes can become manual anchors")
    return conn.execute(
        """INSERT INTO silhouette_anchors (frame_ref,morphology,annotated_by)
           VALUES (%s,%s,%s) RETURNING *""", (ref, form.morphology, actor),
    ).fetchone()


def reference(conn, code):
    return conn.execute(
        """SELECT o.*,a.morphology FROM droplet_observations o
           JOIN teaching_slides s ON s.code=o.slide_code
           LEFT JOIN silhouette_anchors a USING (frame_ref)
           WHERE s.reference_stock AND s.station_code=%s AND NOT o.clipped
           ORDER BY (a.morphology IS NULL),o.frame_ref LIMIT 144""",
        (code,),
    ).fetchall()
