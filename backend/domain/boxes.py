from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from core.errors import DomainError
from domain.anchors import Morphology
from domain.contours import archive_status
from domain.diagnosis import evaluation
from domain.slides import slide, station
from domain.versioning import ensure_version, get, latest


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


def _slot_verdict(conn, item, slot_row):
    """Evaluation governing a slot: the sealed version for witnessed boxes,
    otherwise the station's current reference version."""
    if item["witnessed_by"]:
        version_id = item["reference_version_id"]
    else:
        current = latest(conn, item["station_code"])
        version_id = current["id"] if current else None
    verdict = evaluation(conn, slot_row["frame_ref"], version_id) if version_id else None
    return version_id, verdict


def _slot_view(conn, item, slot_row):
    expected = item["example_shape" if slot_row["slot"] == "target" else "contrast_shape"]
    version_id, verdict = _slot_verdict(conn, item, slot_row)
    observation = conn.execute(
        "SELECT mount_mark FROM droplet_observations WHERE frame_ref=%s",
        (slot_row["frame_ref"],),
    ).fetchone()
    view = {
        "slot": slot_row["slot"],
        "slide_code": slot_row["slide_code"],
        "frame_ref": slot_row["frame_ref"],
        "inserted_by": slot_row["inserted_by"],
        "mount_mark": observation["mount_mark"] if observation else None,
        "expected_morphology": expected,
        "reference_version_id": version_id,
    }
    if verdict is None:
        # 重判未完成：留片，标记待判。
        view.update({
            "status": "pending_rejudge",
            "morphology": None,
            "confidence": None,
            "stable": False,
            "destabilizing_contours": [],
        })
        return view
    fits_slot = verdict["morphology"] == expected
    passed = verdict["stable"] and fits_slot
    view.update({
        "status": "passed" if passed else "failed",
        "morphology": verdict["morphology"],
        "confidence": verdict["confidence"],
        "stable": verdict["stable"],
        "probabilities": verdict["probabilities"],
        "destabilizing_contours": verdict["destabilizing_contours"],
        "evaluated_at": verdict["evaluated_at"],
    })
    if not fits_slot:
        view["failure_reason"] = "morphology no longer matches this slot"
    elif not verdict["stable"]:
        view["failure_reason"] = (
            "unstable against leave-one-contour-out reruns: "
            f"{len(verdict['destabilizing_contours'])} outline(s) overturn the verdict"
        )
    return view


def insert(conn, code, form, actor):
    item = teaching_box(conn, code, lock=True)
    if item["witnessed_by"]:
        raise DomainError(409, "Witnessed teaching boxes are sealed")
    source = slide(conn, form.slide_code, lock=True)
    record = archive_status(conn, source["code"])
    if not record or source["station_code"] != item["station_code"]:
        raise DomainError(409, "Both box slides need archived evidence from the same fixed station")
    expected = item["example_shape" if form.slot == "target" else "contrast_shape"]
    # The slide must currently clear the full stability gate for its slot.
    current = latest(conn, item["station_code"])
    if current is None:
        raise DomainError(409, "Station reference library has no frozen version yet")
    verdict = evaluation(conn, record["frame_ref"], current["id"])
    if verdict is None:
        raise DomainError(409, "Archived slide has no verdict on the current reference version")
    if verdict["morphology"] != expected:
        raise DomainError(409, "Archived slide morphology does not match this slot")
    if not verdict["stable"]:
        raise DomainError(409, "Archived slide no longer passes the stability gate")
    return conn.execute(
        """INSERT INTO morphology_slots
           (box_code,slot,slide_code,frame_ref,inserted_by,reference_version_id)
           VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
        (code, form.slot, source["code"], record["frame_ref"], actor, current["id"]),
    ).fetchone()


def contents(conn, code):
    item = teaching_box(conn, code)
    slots = conn.execute(
        "SELECT * FROM morphology_slots WHERE box_code=%s ORDER BY slot DESC", (code,),
    ).fetchall()
    slot_views = [_slot_view(conn, item, slot_row) for slot_row in slots]
    current = latest(conn, item["station_code"])
    sealed = item["witnessed_by"] is not None
    response = {
        **item,
        "sealed": sealed,
        "current_reference_version": current,
        "reference_version": get(conn, item["reference_version_id"])
        if item["reference_version_id"] else None,
        "slides": slot_views,
    }
    if sealed:
        response["rejudge_status"] = "sealed_original_verdict"
    elif not slot_views:
        response["rejudge_status"] = "empty"
    elif any(view["status"] == "pending_rejudge" for view in slot_views):
        response["rejudge_status"] = "pending"
    elif all(view["status"] == "passed" for view in slot_views):
        response["rejudge_status"] = "current"
    else:
        response["rejudge_status"] = "failed"
    return response


def witness(conn, code, actor):
    row = teaching_box(conn, code, lock=True)
    if row["witnessed_by"]:
        # Idempotent: already sealed, keep the original verdict untouched.
        return contents(conn, code)
    slots = conn.execute(
        "SELECT * FROM morphology_slots WHERE box_code=%s ORDER BY slot DESC", (code,),
    ).fetchall()
    if len(slots) != 2:
        raise DomainError(409, "Witness both original evidence frames before releasing the pair")
    # Lock the station/version here.  A concurrent reference supplementation
    # either committed first (we judge its new version) or is blocked until we
    # seal; whichever transaction commits first is the binding one.
    version = ensure_version(conn, row["station_code"], actor)
    failures = []
    for slot_row in slots:
        expected = row["example_shape" if slot_row["slot"] == "target" else "contrast_shape"]
        verdict = evaluation(conn, slot_row["frame_ref"], version["id"])
        if verdict is None:
            failures.append(f"{slot_row['slot']}: rejudgement against version {version['version']} is still pending")
            continue
        if verdict["morphology"] != expected:
            failures.append(f"{slot_row['slot']}: morphology {verdict['morphology']} does not fit the slot")
        if not verdict["stable"]:
            failures.append(
                f"{slot_row['slot']}: unstable, contours "
                f"{[c['frame_ref'] for c in verdict['destabilizing_contours']]} overturn the verdict"
            )
    if failures:
        # 未通过：留片，不签。
        raise DomainError(409, "Both slides must pass on the same reference version before witnessing: "
                               + "; ".join(failures))
    conn.execute(
        "UPDATE morphology_slots SET reference_version_id=%s WHERE box_code=%s",
        (version["id"], code),
    )
    conn.execute(
        "UPDATE morphology_boxes SET witnessed_by=%s, reference_version_id=%s WHERE code=%s",
        (actor, version["id"], code),
    )
    return contents(conn, code)
