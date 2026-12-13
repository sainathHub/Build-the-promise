"""Production stand-in: lines, calendars, maintenance, downtime, overtime options,
routings, work orders and 12 months of planned-versus-actual history."""
from fastapi import Body, Header, HTTPException
from pydantic import BaseModel

from common import clock
from common.standin import make_app

app, store = make_app("production", "Production stand-in")

KINDS = {"lines": "id", "calendars": "id", "maintenance": "id", "downtime": "id", "overtime_options": "id",
         "overtime_applied": "id", "routings": "item_id", "work_orders": "id", "history": "work_order_id"}


@app.post("/factories/{factory_id}/import")
def import_bundle(factory_id: str, bundle: dict = Body(...)):
    """Replace this factory's production data with the bundle's `production` section,
    plus `factory` (name, timezone, policies)."""
    with store.tx() as c:
        c.execute("DELETE FROM docs WHERE factory_id=?", (factory_id,))
        store.put(c, factory_id, "factory", factory_id, bundle["factory"])
        counts = {}
        for kind, idf in KINDS.items():
            rows = bundle.get(kind, [])
            for r in rows:
                store.put(c, factory_id, kind, str(r[idf]), r)
            counts[kind] = len(rows)
        store.emit(c, factory_id, "FACTORY_IMPORTED", counts, source="import")
    return {"factory_id": factory_id, "imported": counts}


@app.get("/factories/{factory_id}")
def factory(factory_id: str):
    f = store.get(factory_id, "factory", factory_id)
    if not f:
        raise HTTPException(404, "unknown factory")
    return f


def _list(kind):
    def handler(factory_id: str):
        return store.all(factory_id, kind)
    return handler


for _kind in ["lines", "calendars", "maintenance", "downtime", "overtime_options", "overtime_applied", "routings"]:
    app.get(f"/factories/{{factory_id}}/{_kind.replace('_', '-')}", name=_kind)(_list(_kind))


@app.get("/factories/{factory_id}/work-orders")
def work_orders(factory_id: str, status: str | None = None):
    rows = store.all(factory_id, "work_orders")
    if status == "open":
        rows = [w for w in rows if w["status"] in ("PLANNED", "IN_PROGRESS")]
    elif status:
        rows = [w for w in rows if w["status"] == status]
    return rows


@app.get("/factories/{factory_id}/history")
def history(factory_id: str, from_: str | None = None, to: str | None = None):
    rows = store.all(factory_id, "history")
    return [h for h in rows if (not from_ or h["planned_completion"] >= from_) and (not to or h["planned_completion"] <= to)]


# ---- writes (each one emits an event the engine polls) ----------------------
class DowntimeIn(BaseModel):
    line_id: str
    start: str
    end: str
    reason: str = ""
    occurred_at: str | None = None
    source: str = "external"


@app.post("/factories/{factory_id}/downtime")
def add_downtime(factory_id: str, d: DowntimeIn, idempotency_key: str | None = Header(None)):
    with store.tx() as c:
        prior = store.idem_get(c, idempotency_key and f"dt:{factory_id}:{idempotency_key}")
        if prior:
            return prior
        n = len(store.all(factory_id, "downtime", c)) + 1
        data = d.model_dump(exclude={"source", "occurred_at"}) | {"id": f"DT-{n:04d}"}
        store.put(c, factory_id, "downtime", data["id"], data)
        store.emit(c, factory_id, "DOWNTIME_ADDED", data, occurred_at=d.occurred_at, source=d.source)
        store.idem_put(c, idempotency_key and f"dt:{factory_id}:{idempotency_key}", data)
    return data


class Segment(BaseModel):
    day: str
    minutes: float


class WorkOrderIn(BaseModel):
    item_id: str
    qty: float
    line_id: str
    operation_seq: int = 1
    segments: list[Segment]
    sales_order_id: str | None = None
    source: str = "external"


@app.post("/factories/{factory_id}/work-orders")
def create_work_order(factory_id: str, w: WorkOrderIn, idempotency_key: str = Header(...)):
    with store.tx() as c:
        prior = store.idem_get(c, f"wo:{factory_id}:{idempotency_key}")
        if prior:
            return prior
        n = c.execute("SELECT COUNT(*) FROM docs WHERE factory_id=? AND kind='work_orders'", (factory_id,)).fetchone()[0]
        wid = f"WO-{n + 1:05d}"
        while store.get(factory_id, "work_orders", wid, c):
            n += 1
            wid = f"WO-{n + 1:05d}"
        segs = sorted([s.model_dump() for s in w.segments], key=lambda s: s["day"])
        data = w.model_dump(exclude={"source"}) | {
            "id": wid, "status": "PLANNED", "segments": segs, "sequence": segs[0]["day"] + "~" + wid if segs else wid,
            "planned_start": segs[0]["day"] if segs else None, "planned_end": segs[-1]["day"] if segs else None}
        store.put(c, factory_id, "work_orders", wid, data)
        store.emit(c, factory_id, "WORK_ORDER_CREATED", {"id": wid, "line_id": w.line_id, "item_id": w.item_id,
                                                         "sales_order_id": w.sales_order_id}, source=w.source)
        store.idem_put(c, f"wo:{factory_id}:{idempotency_key}", data)
    return data


@app.patch("/factories/{factory_id}/work-orders/{wo_id}")
def update_work_order(factory_id: str, wo_id: str, patch: dict = Body(...), idempotency_key: str | None = Header(None)):
    """Fields: line_id, segments, status, delay_minutes (work running late), actual_completion,
    completed_qty, occurred_at, source."""
    source = patch.pop("source", "external")
    occurred_at = patch.pop("occurred_at", None)
    with store.tx() as c:
        prior = store.idem_get(c, idempotency_key and f"wop:{factory_id}:{idempotency_key}")
        if prior:
            return prior
        wo = store.get(factory_id, "work_orders", wo_id, c)
        if not wo:
            raise HTTPException(404, "work order not found")
        event = "WORK_ORDER_UPDATED"
        if "delay_minutes" in patch:
            extra = float(patch.pop("delay_minutes"))
            last = wo["segments"][-1]["day"]
            wo["segments"].append({"day": last, "minutes": extra})
            wo["delay_minutes"] = wo.get("delay_minutes", 0) + extra
            event = "WORK_ORDER_LATE"
        for k in ("line_id", "status", "actual_completion", "completed_qty"):
            if k in patch:
                wo[k] = patch[k]
        if "segments" in patch:
            wo["segments"] = sorted(patch["segments"], key=lambda s: s["day"])
        if wo["segments"]:
            wo["planned_end"] = max(s["day"] for s in wo["segments"])
        if wo.get("status") == "COMPLETED" and wo.get("actual_completion"):
            store.put(c, factory_id, "history", wo_id, {
                "work_order_id": wo_id, "item_id": wo["item_id"], "line_id": wo["line_id"],
                "planned_completion": wo.get("original_planned_end", wo["planned_end"]),
                "actual_completion": wo["actual_completion"], "planned_qty": wo["qty"],
                "completed_qty": wo.get("completed_qty", wo["qty"])})
            event = "WORK_ORDER_COMPLETED"
        store.put(c, factory_id, "work_orders", wo_id, wo)
        store.emit(c, factory_id, event, {"id": wo_id, "line_id": wo["line_id"], **{k: v for k, v in patch.items() if k != "segments"},
                                          "delay_minutes": wo.get("delay_minutes", 0) if event == "WORK_ORDER_LATE" else None},
                   occurred_at=occurred_at, source=source)
        store.idem_put(c, idempotency_key and f"wop:{factory_id}:{idempotency_key}", wo)
    return wo


class OvertimeIn(BaseModel):
    line_id: str
    day: str
    minutes: float
    cost_per_hour: float
    decision_ref: str
    source: str = "engine"


@app.post("/factories/{factory_id}/overtime")
def apply_overtime(factory_id: str, o: OvertimeIn, idempotency_key: str = Header(...)):
    with store.tx() as c:
        prior = store.idem_get(c, f"ot:{factory_id}:{idempotency_key}")
        if prior:
            return prior
        oid = f"OTA-{idempotency_key}"
        data = o.model_dump(exclude={"source"}) | {"id": oid, "applied_at": clock.now_iso()}
        store.put(c, factory_id, "overtime_applied", oid, data)
        store.emit(c, factory_id, "OVERTIME_APPLIED", data, source=o.source)
        store.idem_put(c, f"ot:{factory_id}:{idempotency_key}", data)
    return data
