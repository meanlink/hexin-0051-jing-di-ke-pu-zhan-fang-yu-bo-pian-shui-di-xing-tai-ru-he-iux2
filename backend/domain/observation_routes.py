from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.jobs import enqueue
from domain.anchors import AnchorForm, annotate, reference
from domain.archives import ArchiveForm, archive
from domain.contours import ContourForm, archive_status, frame, observe, read_frames
from domain.diagnosis import finding
from domain.slides import SlideForm, register, slide, station

router = APIRouter(tags=["Glass specimens and observation stations"])


@router.get("/stations/{code}/reference")
def station_reference(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {**station(conn, code), "library": reference(conn, code)}


@router.get("/slides/{code}")
def slide_detail(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return {**slide(conn, code), "observations": read_frames(conn, code),
                "archive": archive_status(conn, code)}


@router.post("/slides", status_code=201)
def create_slide(form: SlideForm, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return register(conn, form)


@router.post("/slides/{code}/observations", status_code=201)
def record_frame(code: str, form: ContourForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return observe(conn, code, form, user["username"])


@router.post("/frames/{ref}/anchor", status_code=201)
def add_anchor(ref: str, form: AnchorForm, user=Depends(allow("admin"))):
    with transaction() as conn:
        return annotate(conn, ref, form, user["username"])


@router.post("/frames/{ref}/diagnosis", status_code=202)
def score_frame(ref: str, _user=Depends(allow("operator"))):
    with transaction() as conn:
        frame(conn, ref)
        return enqueue(conn, "classify_drop_silhouette", {"ref": ref})


@router.get("/frames/{ref}/diagnosis")
def review_score(ref: str, _user=Depends(allow())):
    with transaction() as conn:
        return finding(conn, ref)


@router.post("/slides/{code}/archive", status_code=201)
def pin_evidence(code: str, form: ArchiveForm, user=Depends(allow("admin"))):
    with transaction() as conn:
        return archive(conn, code, form.frame_ref, user["username"])
