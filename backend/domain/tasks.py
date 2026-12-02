from fastapi.encoders import jsonable_encoder
from core.errors import DomainError
from domain.diagnosis import evaluate


def run(conn, kind, payload):
    if kind != "classify_drop_silhouette":
        raise DomainError(400, "Worker action is unavailable")
    return jsonable_encoder(evaluate(conn, payload["ref"]))
