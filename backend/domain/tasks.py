from fastapi.encoders import jsonable_encoder
from core.errors import DomainError
from domain.boxes import teaching_box
from domain.diagnosis import evaluate


def run(conn, kind, payload):
    if kind == "classify_drop_silhouette":
        return jsonable_encoder(evaluate(conn, payload["ref"]))
    if kind == "rejudge_box_slides":
        item = teaching_box(conn, payload["box_code"])
        if item["witnessed_by"]:
            return {"box_code": item["code"], "skipped": "sealed box keeps its original verdict"}
        slots = conn.execute(
            "SELECT frame_ref FROM morphology_slots WHERE box_code=%s", (item["code"],),
        ).fetchall()
        results = [jsonable_encoder(evaluate(conn, row["frame_ref"])) for row in slots]
        return {"box_code": item["code"], "rejudged": results}
    raise DomainError(400, "Worker action is unavailable")
