from hashlib import sha256
import json

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.anchors import reference
from domain.contours import frame
from domain.propagation import infer
from domain.slides import slide


def finding(conn, ref):
    row = conn.execute("SELECT * FROM slide_findings WHERE frame_ref=%s", (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Contour frame has no diagnosis")
    return row


def evaluate(conn, ref):
    capture = frame(conn, ref, lock=True)
    if conn.execute("SELECT 1 FROM slide_findings WHERE frame_ref=%s", (ref,)).fetchone():
        return finding(conn, ref)
    item = slide(conn, capture["slide_code"])
    if item["reference_stock"]:
        raise DomainError(409, "Reference silhouettes are catalogued as anchors or unlabelled examples")
    if capture["clipped"]:
        library, label, confidence, probabilities = [], "recapture", 0, {}
    else:
        library = reference(conn, item["station_code"])
        label, confidence, probabilities = infer(library, capture)
    labeled_count = sum(row["morphology"] is not None for row in library)
    digest = sha256(json.dumps([capture, library], sort_keys=True, default=str).encode()).hexdigest()
    return conn.execute(
        """INSERT INTO slide_findings
           (frame_ref,morphology,probabilities,confidence,anchor_count,unmarked_count,feature_digest)
           VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *""",
        (ref, label, Jsonb(probabilities), confidence, labeled_count, len(library) - labeled_count, digest),
    ).fetchone()
