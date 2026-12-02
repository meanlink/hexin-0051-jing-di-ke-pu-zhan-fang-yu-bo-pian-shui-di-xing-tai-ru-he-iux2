from hashlib import sha256
import json

from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain.contours import frame
from domain.propagation import infer
from domain.slides import slide
from domain.versioning import VERSION_ACTOR, ensure_version, get, snapshot


def finding(conn, ref):
    """Latest evaluation of a frame, kept as the canonical finding row."""
    row = conn.execute("SELECT * FROM slide_findings WHERE frame_ref=%s", (ref,)).fetchone()
    if row is None:
        raise DomainError(404, "Contour frame has no diagnosis")
    return row


def evaluation(conn, ref, version_id: int):
    return conn.execute(
        "SELECT * FROM slide_evaluations WHERE frame_ref=%s AND reference_version_id=%s",
        (ref, version_id),
    ).fetchone()


def _persist(conn, capture, version, label, confidence, probabilities, library,
             stable, destabilizing, actor):
    ref = capture["frame_ref"]
    labeled_count = sum(row["morphology"] is not None for row in library)
    unmarked_count = len(library) - labeled_count
    digest = sha256(
        json.dumps([capture, version["library_digest"], library],
                   sort_keys=True, default=str).encode()
    ).hexdigest()
    conn.execute(
        """INSERT INTO slide_evaluations
           (frame_ref,reference_version_id,morphology,probabilities,confidence,stable,
            destabilizing_contours,anchor_count,unmarked_count,feature_digest,evaluated_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (frame_ref,reference_version_id) DO NOTHING""",
        (ref, version["id"], label, Jsonb(probabilities), confidence, stable,
         Jsonb(destabilizing), labeled_count, unmarked_count, digest, actor),
    )
    # slide_findings stays as the latest evaluation so existing archive/slot
    # foreign keys and the review endpoint keep their canonical row.
    conn.execute(
        """INSERT INTO slide_findings
           (frame_ref,morphology,probabilities,confidence,anchor_count,unmarked_count,
            feature_digest,reference_version_id,stable,destabilizing_contours)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (frame_ref) DO UPDATE SET
             morphology=EXCLUDED.morphology, probabilities=EXCLUDED.probabilities,
             confidence=EXCLUDED.confidence, anchor_count=EXCLUDED.anchor_count,
             unmarked_count=EXCLUDED.unmarked_count, feature_digest=EXCLUDED.feature_digest,
             reference_version_id=EXCLUDED.reference_version_id,
             stable=EXCLUDED.stable,
             destabilizing_contours=EXCLUDED.destabilizing_contours""",
        (ref, label, Jsonb(probabilities), confidence, labeled_count,
         len(library) - labeled_count, digest, version["id"], stable,
         Jsonb(destabilizing)),
    )
    return evaluation(conn, ref, version["id"])


def evaluate(conn, ref, actor: str = VERSION_ACTOR):
    """Score a frame against the current reference version.

    A full-library baseline diagnosis is computed first, then the inference is
    repeated once per unlabelled reference contour with that single contour
    masked.  A frame is only stable when every run keeps the same slot
    morphology and clears the original 0.60 confidence gate; each masked
    contour that changes the verdict is recorded as a destabilising contour.
    Re-running against an already evaluated (frame, version) is idempotent so
    failed calculations can simply be retried.
    """
    capture = frame(conn, ref, lock=True)
    item = slide(conn, capture["slide_code"])
    if item["reference_stock"]:
        raise DomainError(409, "Reference silhouettes are catalogued as anchors or unlabelled examples")

    version = ensure_version(conn, item["station_code"], actor)
    existing = evaluation(conn, ref, version["id"])
    if existing is not None:
        # Keep the canonical latest-finding row aligned with the current version.
        conn.execute(
            """UPDATE slide_findings SET morphology=%s,probabilities=%s,confidence=%s,
               anchor_count=%s,unmarked_count=%s,feature_digest=%s,
               reference_version_id=%s,stable=%s,destabilizing_contours=%s
               WHERE frame_ref=%s""",
            (existing["morphology"], Jsonb(existing["probabilities"]),
             existing["confidence"], existing["anchor_count"],
             existing["unmarked_count"], existing["feature_digest"],
             version["id"], existing["stable"],
             Jsonb(existing["destabilizing_contours"]), ref),
        )
        return existing

    library = snapshot(conn, item["station_code"])
    if capture["clipped"]:
        return _persist(conn, capture, version, "recapture", 0, {}, library,
                        False, [], actor)

    label, confidence, probabilities = infer(library, capture)
    stable = label in {"bead", "film", "split"} and confidence >= 0.60
    destabilizing: list[dict] = []
    for index, contour in enumerate(library):
        if contour["morphology"] is not None:
            continue
        masked = [row for pos, row in enumerate(library) if pos != index]
        try:
            masked_label, masked_confidence, _ = infer(masked, capture)
        except DomainError as exc:
            masked_label, masked_confidence = f"error:{exc.detail}", 0.0
        if masked_label != label or masked_confidence < 0.60:
            stable = False
            destabilizing.append({
                "frame_ref": contour["frame_ref"],
                "baseline_morphology": label,
                "masked_morphology": masked_label,
                "masked_confidence": round(float(masked_confidence), 6),
            })
    return _persist(conn, capture, version, label, confidence, probabilities,
                    library, stable, destabilizing, actor)


def version_summary(conn, version_id: int):
    return get(conn, version_id)
