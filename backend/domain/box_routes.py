from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.boxes import BoxForm, SlotForm, contents, create, insert, witness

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


@router.post("/{code}/witness")
def sign_box(code: str, user=Depends(allow("admin"))):
    with transaction() as conn:
        return witness(conn, code, user["username"])
