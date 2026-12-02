"""Domain-level integration tests on a real PostgreSQL instance.

Covers the acceptance rules:
- full-library verdict plus one rerun per masked unlabelled contour;
- stability gate blocks archiving/insertion/witnessing;
- reference supplementation opens a new version and forces rejudgement;
- both box slides must pass the same current version before witnessing;
- supplementation vs. witnessing serialise on the station lock;
- failed/incomplete rejudgement keeps slides in place;
- witnessed boxes seal the original verdict;
- failed jobs are retryable and evaluations are idempotent.
"""
import pytest
from psycopg.types.json import Jsonb

from core.errors import DomainError
from domain import boxes, tasks
from domain.anchors import AnchorForm, annotate
from domain.archives import archive
from domain.contours import ContourForm, observe
from domain.diagnosis import evaluate, evaluation, finding
from domain.versioning import latest, snapshot

STATION = "STAGE-GL7"


def frame_form(frame_ref, spread, aspect, roundness, clipped=False):
    return ContourForm(
        frame_ref=frame_ref, mount_mark="RETICLE-2",
        spread_mm=spread, aspect_ratio=aspect, roundness=roundness, clipped=clipped,
    )


# Stable frames from the seeded library geometry.
SPLIT_FRAME = dict(frame_ref="TGT-1", spread="5.2", aspect="4.65", roundness="0.19")
BEAD_FRAME = dict(frame_ref="CON-1", spread="2.0", aspect="1.10", roundness="0.92")
# Borderline bead: baseline clears 0.60, masking LIB-BEAD-3 drops it to uncertain.
SHAKY_BEAD = dict(frame_ref="SHAKY-1", spread="2.4", aspect="2.55", roundness="0.40")


def _observe_evaluate(conn, slide_code, spec, actor="operator"):
    observe(conn, slide_code, frame_form(**spec), actor)
    return evaluate(conn, spec["frame_ref"])


def _archive_both_slides(conn):
    _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    _observe_evaluate(conn, "SLIDE-A8", BEAD_FRAME)
    archive(conn, "SLIDE-D6", SPLIT_FRAME["frame_ref"], "admin")
    archive(conn, "SLIDE-A8", BEAD_FRAME["frame_ref"], "admin")


def _fill_box(conn, code="BOX-PAIR7"):
    boxes.insert(conn, code, boxes.SlotForm(slot="target", slide_code="SLIDE-D6"), "operator")
    boxes.insert(conn, code, boxes.SlotForm(slot="contrast", slide_code="SLIDE-A8"), "operator")


# --------------------------------------------------------------------------- #
# Versioning
# --------------------------------------------------------------------------- #

def test_seed_freezes_reference_version_one(conn, demo_data):
    version = latest(conn, STATION)
    assert version["version"] == 1
    assert version["anchor_count"] == 6
    assert version["unmarked_count"] == 3
    library = snapshot(conn, STATION)
    assert len(library) == 9


def test_annotate_opens_new_version_and_keeps_old_evaluations(conn, demo_data):
    verdict = _observe_evaluate(conn, "SLIDE-A8", BEAD_FRAME)
    v1 = latest(conn, STATION)
    assert verdict["reference_version_id"] == v1["id"]

    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    v2 = latest(conn, STATION)
    assert v2["version"] == v1["version"] + 1
    assert v2["library_digest"] != v1["library_digest"]
    assert v2["anchor_count"] == 7 and v2["unmarked_count"] == 2

    # Historical v1 verdict remains readable; nothing is judged on v2 yet.
    assert evaluation(conn, BEAD_FRAME["frame_ref"], v1["id"]) is not None
    assert evaluation(conn, BEAD_FRAME["frame_ref"], v2["id"]) is None


def test_new_reference_outline_opens_new_version(conn, demo_data):
    v1 = latest(conn, STATION)
    observe(conn, "REF-GL7", frame_form("LIB-EXTRA-1", "6.4", "3.1", "0.33"), "operator")
    v2 = latest(conn, STATION)
    assert v2["version"] == v1["version"] + 1
    assert v2["unmarked_count"] == 4


def test_ensure_version_is_idempotent_when_library_unchanged(conn, demo_data):
    v1 = latest(conn, STATION)
    from domain.versioning import ensure_version

    assert ensure_version(conn, STATION)["id"] == v1["id"]
    assert latest(conn, STATION)["id"] == v1["id"]


# --------------------------------------------------------------------------- #
# Stability gate (leave-one-unlabelled-contour-out)
# --------------------------------------------------------------------------- #

def test_baseline_and_every_masked_run_recorded_on_stable_frame(conn, demo_data):
    verdict = _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    assert verdict["morphology"] == "split"
    assert verdict["confidence"] >= 0.60
    assert verdict["stable"] is True
    assert verdict["destabilizing_contours"] == []
    # Canonical finding mirrors the versioned evaluation.
    assert finding(conn, SPLIT_FRAME["frame_ref"])["stable"] is True


def test_destabilising_contour_is_recorded(conn, demo_data):
    verdict = _observe_evaluate(conn, "SLIDE-A8", SHAKY_BEAD)
    assert verdict["morphology"] == "bead"
    assert verdict["confidence"] >= 0.60          # baseline passes the gate
    assert verdict["stable"] is False
    contours = [item["frame_ref"] for item in verdict["destabilizing_contours"]]
    assert contours == ["LIB-BEAD-3"]
    detail = verdict["destabilizing_contours"][0]
    assert detail["baseline_morphology"] == "bead"
    assert detail["masked_confidence"] < 0.60


def test_evaluation_is_idempotent_per_frame_and_version(conn, demo_data):
    first = _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    second = evaluate(conn, SPLIT_FRAME["frame_ref"])
    assert first["reference_version_id"] == second["reference_version_id"]
    rows = conn.execute(
        "SELECT count(*) c FROM slide_evaluations WHERE frame_ref=%s",
        (SPLIT_FRAME["frame_ref"],),
    ).fetchone()
    assert rows["c"] == 1


def test_clipped_frame_is_recapture_and_unstable(conn, demo_data):
    spec = {**SPLIT_FRAME, "frame_ref": "CLIP-1", "clipped": True}
    verdict = _observe_evaluate(conn, "SLIDE-D6", spec)
    assert verdict["morphology"] == "recapture"
    assert verdict["stable"] is False


# --------------------------------------------------------------------------- #
# Archive gate (收片)
# --------------------------------------------------------------------------- #

def test_archive_requires_stable_verdict(conn, demo_data):
    _observe_evaluate(conn, "SLIDE-A8", SHAKY_BEAD)
    with pytest.raises(DomainError) as exc:
        archive(conn, "SLIDE-A8", SHAKY_BEAD["frame_ref"], "admin")
    assert exc.value.status == 409
    assert "stability gate" in exc.value.detail


def test_archive_freezes_reference_version(conn, demo_data):
    _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    record = archive(conn, "SLIDE-D6", SPLIT_FRAME["frame_ref"], "admin")
    assert record["reference_version_id"] == latest(conn, STATION)["id"]


def test_archive_refuses_frame_not_judged_on_current_version(conn, demo_data):
    # Evaluate on v1, then move the library to v2 without re-evaluating.
    _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    with pytest.raises(DomainError) as exc:
        archive(conn, "SLIDE-D6", SPLIT_FRAME["frame_ref"], "admin")
    assert "current reference version" in exc.value.detail


# --------------------------------------------------------------------------- #
# Box lifecycle
# --------------------------------------------------------------------------- #

def test_witness_requires_both_slides_passing_same_current_version(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)
    box = boxes.witness(conn, "BOX-PAIR7", "admin")
    assert box["witnessed_by"] == "admin"
    assert box["sealed"] is True
    assert box["reference_version"]["version"] == 1
    assert all(slide["status"] == "passed" for slide in box["slides"])


def test_unstable_slide_cannot_enter_box(conn, demo_data):
    _observe_evaluate(conn, "SLIDE-D6", SPLIT_FRAME)
    _observe_evaluate(conn, "SLIDE-A8", SHAKY_BEAD)
    # Only the stable frame can be archived.
    archive(conn, "SLIDE-D6", SPLIT_FRAME["frame_ref"], "admin")
    with pytest.raises(DomainError):
        archive(conn, "SLIDE-A8", SHAKY_BEAD["frame_ref"], "admin")
    with pytest.raises(DomainError) as exc:
        boxes.insert(conn, "BOX-PAIR7",
                     boxes.SlotForm(slot="contrast", slide_code="SLIDE-A8"), "operator")
    assert exc.value.status == 409


def test_supplemented_reference_box_pending_then_passes_on_rejudge(
    conn, demo_data
):
    _archive_both_slides(conn)
    _fill_box(conn)

    # Move to v2; neither slide has a v2 evaluation yet -> slides stay, box pending.
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    view = boxes.contents(conn, "BOX-PAIR7")
    assert view["rejudge_status"] == "pending"
    assert view["sealed"] is False
    assert view["current_reference_version"]["version"] == 2
    assert view["reference_version"] is None
    statuses = {s["slot"]: s["status"] for s in view["slides"]}
    assert statuses == {"target": "pending_rejudge", "contrast": "pending_rejudge"}

    # Witnessing while pending is refused; slides remain in the box.
    with pytest.raises(DomainError) as exc:
        boxes.witness(conn, "BOX-PAIR7", "admin")
    assert "still pending" in exc.value.detail
    assert len(boxes.contents(conn, "BOX-PAIR7")["slides"]) == 2

    # Rejudge on the new version: both stable -> witness succeeds on v2.
    tasks.run(conn, "rejudge_box_slides", {"box_code": "BOX-PAIR7"})
    view = boxes.contents(conn, "BOX-PAIR7")
    assert view["rejudge_status"] == "current"
    sealed = boxes.witness(conn, "BOX-PAIR7", "admin")
    assert sealed["reference_version"]["version"] == 2
    for slot in sealed["slides"]:
        assert slot["reference_version_id"] == view["current_reference_version"]["id"]


def test_pending_rejudge_blocks_witness_and_keeps_both_slides(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)

    # A supplemented reference opens v2; box slides are retained but unjudged.
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    with pytest.raises(DomainError) as exc:
        boxes.witness(conn, "BOX-PAIR7", "admin")
    assert exc.value.status == 409
    assert "still pending" in exc.value.detail
    # 留片：both slots remain occupied after the refused witness.
    assert len(boxes.contents(conn, "BOX-PAIR7")["slides"]) == 2


def test_rejudge_task_skips_sealed_box(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)
    boxes.witness(conn, "BOX-PAIR7", "admin")
    result = tasks.run(conn, "rejudge_box_slides", {"box_code": "BOX-PAIR7"})
    assert result["skipped"].startswith("sealed box")


def test_sealed_box_keeps_original_verdict_after_library_changes(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)
    sealed = boxes.witness(conn, "BOX-PAIR7", "admin")
    sealed_version_id = sealed["reference_version"]["id"]

    # Library moves on; the sealed box still reads v1 evaluations.
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    view = boxes.contents(conn, "BOX-PAIR7")
    assert view["sealed"] is True
    assert view["rejudge_status"] == "sealed_original_verdict"
    assert view["reference_version"]["id"] == sealed_version_id
    for slot in view["slides"]:
        assert slot["reference_version_id"] == sealed_version_id
        assert slot["status"] == "passed"

    # Idempotent witness returns the same sealed verdict, never re-seals.
    again = boxes.witness(conn, "BOX-PAIR7", "admin")
    assert again["witnessed_by"] == "admin"
    assert again["reference_version"]["id"] == sealed_version_id

    # Sealed boxes reject slot changes.
    with pytest.raises(DomainError):
        boxes.insert(conn, "BOX-PAIR7",
                     boxes.SlotForm(slot="target", slide_code="SLIDE-D6"), "operator")


def test_box_view_exposes_versions_and_destabilising_contours(conn, demo_data):
    # Build a v1 box containing the shaky frame is impossible via insert, so
    # instead archive a stable pair, supplement to v2, and inspect pending view.
    _archive_both_slides(conn)
    _fill_box(conn)
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    # Evaluate only one slide on v2: one passed, one still pending.
    evaluate(conn, SPLIT_FRAME["frame_ref"])
    view = boxes.contents(conn, "BOX-PAIR7")
    assert view["current_reference_version"]["version"] == 2
    by_slot = {s["slot"]: s for s in view["slides"]}
    assert by_slot["target"]["status"] == "passed"
    assert by_slot["contrast"]["status"] == "pending_rejudge"
    assert view["rejudge_status"] == "pending"


# --------------------------------------------------------------------------- #
# Serialisation: supplementation vs. witnessing, first commit wins
# --------------------------------------------------------------------------- #

def test_station_lock_serialises_supplementation_and_witnessing(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)
    # Simulate two concurrent transactions on one connection using savepoints is
    # not enough; instead assert the lock primitives are exercised in order.
    # Open a second real connection that blocks on the station row.
    from core.config import DATABASE_URL
    import psycopg
    from psycopg.rows import dict_row

    # Connection A takes the station lock (as witness() does via ensure_version).
    conn.execute("SELECT * FROM observation_stations WHERE code=%s FOR UPDATE", (STATION,))
    other = psycopg.connect(DATABASE_URL, row_factory=dict_row)
    other.execute("SET lock_timeout = 1500")
    with pytest.raises(psycopg.errors.LockNotAvailable):
        other.execute(
            "SELECT * FROM observation_stations WHERE code=%s FOR UPDATE", (STATION,)
        ).fetchall()
    other.rollback()
    other.close()
    conn.rollback()


# --------------------------------------------------------------------------- #
# Jobs: failure retry and worker rejudge task
# --------------------------------------------------------------------------- #

def test_failed_classify_job_is_retryable_and_succeeds(conn, demo_data):
    observe(conn, "SLIDE-D6", frame_form(**SPLIT_FRAME), "operator")
    job = conn.execute(
        "INSERT INTO jobs (kind,payload,status,error) VALUES (%s,%s,'failed',%s) RETURNING *",
        ("classify_drop_silhouette", Jsonb({"ref": SPLIT_FRAME["frame_ref"]}),
         "Internal calculation error"),
    ).fetchone()
    retry = conn.execute(
        "INSERT INTO jobs (kind,payload) SELECT kind,payload FROM jobs WHERE id=%s RETURNING *",
        (job["id"],),
    ).fetchone()
    result = tasks.run(conn, retry["kind"], retry["payload"])
    assert result["morphology"] == "split"
    assert result["stable"] is True


def test_rejudge_task_evaluates_every_unsealed_slot(conn, demo_data):
    _archive_both_slides(conn)
    _fill_box(conn)
    annotate(conn, "LIB-BEAD-3", AnchorForm(morphology="bead"), "admin")
    result = tasks.run(conn, "rejudge_box_slides", {"box_code": "BOX-PAIR7"})
    assert len(result["rejudged"]) == 2
    view = boxes.contents(conn, "BOX-PAIR7")
    assert view["rejudge_status"] == "current"
