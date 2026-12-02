from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from core.jobs import enqueue
from domain.boxes import BoxForm, SlotForm, contents, create, insert, teaching_box, witness

router = APIRouter(prefix="/boxes", tags=["Paired teaching slides"])


@router.post("", status_code=201)
def new_box(form: BoxForm, _user=Depends(allow("admin"))):
    with transaction() as conn:
        return create(conn, form)


@router.get("/{code}")
def box_contents(code: str, _user=Depends(allow())):
    with transaction() as conn:
        return contents(conn, code)


@router.post("/{code}/slots", status_code=201)
def place_specimen(code: str, form: SlotForm, user=Depends(allow("operator"))):
    with transaction() as conn:
        return insert(conn, code, form, user["username"])


@router.post("/{code}/rejudge", status_code=202)
def rejudge_box(code: str, user=Depends(allow("operator"))):
    """Re-score every slide in an unsealed box against the current reference
    version.  Sealed boxes are refused: their original verdict is frozen."""
    with transaction() as conn:
        if teaching_box(conn, code)["witnessed_by"]:
            raise DomainError(409, "Witnessed teaching boxes are sealed and keep their original verdict")
        return enqueue(conn, "rejudge_box_slides", {"box_code": code})


@router.post("/{code}/witness")
def sign_box(code: str, user=Depends(allow("admin"))):
    with transaction() as conn:
        return witness(conn, code, user["username"])
