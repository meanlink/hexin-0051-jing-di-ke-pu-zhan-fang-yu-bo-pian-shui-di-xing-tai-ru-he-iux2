"""End-to-end HTTP tests: auth, observations, diagnoses, boxes, jobs."""
import pytest
from starlette.testclient import TestClient

from core.queue_worker import perform_one
from main import app

STATION = "STAGE-GL7"


@pytest.fixture
def client(demo_data):
    # demo_data (and the autouse truncation) is prepared first, so lifespan
    # migrations cannot wipe the users these requests authenticate against.
    return TestClient(app)


def drain_jobs():
    # Drive the real queued-job pipeline synchronously in-process.
    while perform_one():
        pass


def token(client, username, password):
    resp = client.post("/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200
    return resp.json()["access_token"]


@pytest.fixture
def auth(client):
    return {
        role: {"Authorization": f"Bearer {token(client, role, f'{role}-pass')}"}
        for role in ("admin", "operator", "viewer")
    }


def observation(frame_ref, spread, aspect, roundness, clipped=False):
    return {
        "frame_ref": frame_ref, "mount_mark": "RETICLE-2",
        "spread_mm": spread, "aspect_ratio": aspect, "roundness": roundness,
        "clipped": clipped,
    }


def diagnose(client, headers, ref):
    queued = client.post(f"/frames/{ref}/diagnosis", headers=headers)
    assert queued.status_code == 202
    drain_jobs()
    return client.get(f"/frames/{ref}/diagnosis", headers=headers).json()


def test_full_collection_and_witness_flow_over_http(client, auth, demo_data):
    # Reference endpoint exposes the frozen library and version anchors.
    ref = client.get(f"/stations/{STATION}/reference", headers=auth["viewer"]).json()
    assert len(ref["library"]) == 9

    client.post(
        "/slides/SLIDE-D6/observations", headers=auth["operator"],
        json=observation("TGT-1", "5.2", "4.65", "0.19"),
    ).raise_for_status()
    client.post(
        "/slides/SLIDE-A8/observations", headers=auth["operator"],
        json=observation("CON-1", "2.0", "1.10", "0.92"),
    ).raise_for_status()

    split = diagnose(client, auth["operator"], "TGT-1")
    bead = diagnose(client, auth["operator"], "CON-1")
    assert split["morphology"] == "split" and split["stable"] is True
    assert bead["morphology"] == "bead" and bead["stable"] is True

    # Viewer cannot archive; admin can.
    forbidden = client.post(
        "/slides/SLIDE-D6/archive", headers=auth["viewer"], json={"frame_ref": "TGT-1"}
    )
    assert forbidden.status_code == 403
    for code, ref_name in (("SLIDE-D6", "TGT-1"), ("SLIDE-A8", "CON-1")):
        resp = client.post(
            f"/slides/{code}/archive", headers=auth["admin"], json={"frame_ref": ref_name}
        )
        assert resp.status_code == 201, resp.text

    for slot, slide_code in (("target", "SLIDE-D6"), ("contrast", "SLIDE-A8")):
        resp = client.post(
            "/boxes/BOX-PAIR7/slots", headers=auth["operator"],
            json={"slot": slot, "slide_code": slide_code},
        )
        assert resp.status_code == 201, resp.text

    box = client.get("/boxes/BOX-PAIR7", headers=auth["viewer"]).json()
    assert box["rejudge_status"] == "current"
    assert box["current_reference_version"]["version"] == 1
    assert all(slide["status"] == "passed" for slide in box["slides"])

    sealed = client.post("/boxes/BOX-PAIR7/witness", headers=auth["admin"])
    assert sealed.status_code == 200
    body = sealed.json()
    assert body["sealed"] is True
    assert body["reference_version"]["version"] == 1
    assert body["rejudge_status"] == "sealed_original_verdict"

    # Sealed boxes refuse rejudgement and slot edits.
    assert client.post("/boxes/BOX-PAIR7/rejudge", headers=auth["operator"]).status_code == 409
    assert client.post(
        "/boxes/BOX-PAIR7/slots", headers=auth["operator"],
        json={"slot": "target", "slide_code": "SLIDE-D6"},
    ).status_code == 409


def test_unstable_frame_is_rejected_at_archive_and_exposes_contours(client, auth, demo_data):
    client.post(
        "/slides/SLIDE-A8/observations", headers=auth["operator"],
        json=observation("SHAKY-1", "2.4", "2.55", "0.40"),
    ).raise_for_status()
    verdict = diagnose(client, auth["operator"], "SHAKY-1")
    assert verdict["morphology"] == "bead"
    assert verdict["stable"] is False
    assert [c["frame_ref"] for c in verdict["destabilizing_contours"]] == ["LIB-BEAD-3"]

    resp = client.post(
        "/slides/SLIDE-A8/archive", headers=auth["admin"], json={"frame_ref": "SHAKY-1"}
    )
    assert resp.status_code == 409
    assert "stability gate" in resp.json()["detail"]


def test_supplemented_reference_pends_box_until_rejudge_then_seals(client, auth, demo_data):
    client.post("/slides/SLIDE-D6/observations", headers=auth["operator"],
                json=observation("TGT-1", "5.2", "4.65", "0.19")).raise_for_status()
    client.post("/slides/SLIDE-A8/observations", headers=auth["operator"],
                json=observation("CON-1", "2.0", "1.10", "0.92")).raise_for_status()
    diagnose(client, auth["operator"], "TGT-1")
    diagnose(client, auth["operator"], "CON-1")
    for code, ref_name in (("SLIDE-D6", "TGT-1"), ("SLIDE-A8", "CON-1")):
        client.post(f"/slides/{code}/archive", headers=auth["admin"],
                    json={"frame_ref": ref_name}).raise_for_status()
    for slot, slide_code in (("target", "SLIDE-D6"), ("contrast", "SLIDE-A8")):
        client.post("/boxes/BOX-PAIR7/slots", headers=auth["operator"],
                    json={"slot": slot, "slide_code": slide_code}).raise_for_status()

    # Supplement the reference: library moves to v2, box becomes pending.
    resp = client.post("/frames/LIB-BEAD-3/anchor", headers=auth["admin"],
                       json={"morphology": "bead"})
    assert resp.status_code == 201
    view = client.get("/boxes/BOX-PAIR7", headers=auth["admin"]).json()
    assert view["current_reference_version"]["version"] == 2
    assert view["rejudge_status"] == "pending"
    assert client.post("/boxes/BOX-PAIR7/witness", headers=auth["admin"]).status_code == 409

    # Rejudge on the new version, then witness succeeds on v2.
    queued = client.post("/boxes/BOX-PAIR7/rejudge", headers=auth["operator"])
    assert queued.status_code == 202
    drain_jobs()
    view = client.get("/boxes/BOX-PAIR7", headers=auth["admin"]).json()
    assert view["rejudge_status"] == "current"
    sealed = client.post("/boxes/BOX-PAIR7/witness", headers=auth["admin"]).json()
    assert sealed["reference_version"]["version"] == 2


def test_failed_job_retry_endpoint(client, auth, demo_data, conn):
    client.post("/slides/SLIDE-D6/observations", headers=auth["operator"],
                json=observation("TGT-1", "5.2", "4.65", "0.19")).raise_for_status()
    failed = conn.execute(
        "INSERT INTO jobs (kind,payload,status,error) VALUES (%s,%s,'failed',%s) RETURNING id",
        ("classify_drop_silhouette", '{"ref": "TGT-1"}', "Internal calculation error"),
    ).fetchone()
    conn.commit()

    retry = client.post(f"/jobs/{failed['id']}/retry", headers=auth["operator"])
    assert retry.status_code == 202
    new_job = retry.json()
    assert new_job["id"] != failed["id"] and new_job["status"] == "queued"
    drain_jobs()
    finished = client.get(f"/jobs/{new_job['id']}", headers=auth["viewer"]).json()
    assert finished["status"] == "succeeded"
    assert finished["result"]["morphology"] == "split"

    # A succeeded job cannot be retried.
    again = client.post(f"/jobs/{new_job['id']}/retry", headers=auth["operator"])
    assert again.status_code == 409


def test_wrong_mark_and_clipped_capture_are_rejected(client, auth, demo_data):
    bad_mark = client.post(
        "/slides/SLIDE-D6/observations", headers=auth["operator"],
        json=observation("BAD-MARK", "5.2", "4.65", "0.19") | {"mount_mark": "RETICLE-9"},
    )
    assert bad_mark.status_code == 409

    client.post(
        "/slides/SLIDE-D6/observations", headers=auth["operator"],
        json=observation("CLIP-1", "5.2", "4.65", "0.19", clipped=True),
    ).raise_for_status()
    verdict = diagnose(client, auth["operator"], "CLIP-1")
    assert verdict["morphology"] == "recapture"
    assert client.post(
        "/slides/SLIDE-D6/archive", headers=auth["admin"], json={"frame_ref": "CLIP-1"}
    ).status_code == 409
