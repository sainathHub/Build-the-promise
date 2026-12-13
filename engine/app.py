"""Promise engine API. Roles come from the X-User and X-Role headers (demo only)."""
from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from common import clock
from engine import config, decide
from engine.adapters import ServiceError, registered_factories
from engine.db import db
from engine.interpret import enquiries
from engine.likelihood import model as lk
from engine.plan import snapshot as snapmod
from engine.plan.calendar import FactoryCalendar
from engine.plan.model import FactoryModel
from engine.promise import holds as holdmod
from engine.promise import offers
from engine.promise.answer import run_answer
from engine.watch import impact as impactmod
from engine.watch import proposals as propmod
from engine import registry, replay as replaymod, wording, notify

log = logging.getLogger("engine")


def _worker():
    while True:
        time.sleep(config.POLL_SECONDS)
        for f in registered_factories():
            try:
                impactmod.tick(f)
            except Exception as e:  # keep polling; the error is visible in the log
                log.exception("tick failed for %s: %s", f, e)


@asynccontextmanager
async def lifespan(app):
    if config.BACKGROUND_WORKER:
        threading.Thread(target=_worker, daemon=True).start()
    yield


app = FastAPI(title="Promise engine", lifespan=lifespan,
              description="Answers 'can we promise this?', holds what it offers, records commitments and keeps them honest.")


@app.exception_handler(KeyError)
async def _nf(_, e):
    return JSONResponse({"detail": f"not found: {e}"}, 404)


@app.exception_handler(offers.Conflict)
async def _cf(_, e):
    return JSONResponse({"detail": str(e)}, 409)


@app.exception_handler(decide.Forbidden)
async def _fb(_, e):
    return JSONResponse({"detail": str(e)}, 403)


@app.exception_handler(ValueError)
async def _ve(_, e):
    return JSONResponse({"detail": str(e)}, 422)


@app.exception_handler(ServiceError)
async def _se(_, e):
    return JSONResponse({"detail": f"stand-in unavailable: {e}"}, 502)


class Who:
    def __init__(self, user: str, role: str):
        self.user, self.role = user, role


def who(x_user: str | None, x_role: str | None) -> Who:
    if not x_user or x_role not in decide.ROLES:
        raise HTTPException(401, f"send X-User and X-Role (one of {sorted(decide.ROLES)})")
    return Who(x_user, x_role)


def _j(row, *fields):
    d = dict(row)
    for f in fields:
        if d.get(f):
            d[f] = json.loads(d[f])
    return d


# ---- system ------------------------------------------------------------------
@app.get("/health")
def health():
    return {"service": "engine", "ok": True, "now": clock.now_iso(), "llm_enabled": config.llm_enabled(), "factories": registered_factories()}


@app.post("/factories")
def register_factory(body: dict = Body(...)):
    """Register a factory whose data is loaded in the stand-ins. Optional `urls` point at other stand-ins."""
    return registry.register(body["factory_id"], body.get("urls"))


@app.get("/factories")
def factories():
    return [dict(r) | {"urls": json.loads(r["urls"])} for r in db.conn().execute("SELECT * FROM factories")]


@app.post("/admin/tick")
def tick(factory_id: str | None = None):
    """Run the watcher once now (the background worker does this every few seconds)."""
    return {f: impactmod.tick(f) for f in ([factory_id] if factory_id else registered_factories())}


@app.get("/admin/clock")
def get_clock():
    return {"now": clock.now_iso(), "mode": "running from a set start" if clock.is_running() else
            ("frozen" if clock.CLOCK_FILE.exists() else "real time")}


@app.post("/admin/clock")
def set_clock(body: dict = Body(...)):
    if body.get("unfreeze"):
        clock.unfreeze()
    if body.get("freeze"):
        clock.freeze(body["freeze"])
    if body.get("run_from"):
        clock.run_from(body["run_from"])
    if body.get("advance_minutes"):
        clock.advance(float(body["advance_minutes"]))
    return get_clock()


@app.post("/admin/llm")
def set_llm(body: dict = Body(...)):
    import os
    from engine.interpret import llm
    os.environ["LLM_ENABLED"] = "true" if body.get("enabled") else "false"
    llm.use_fake(body.get("fake"))  # 'agreeable' | 'adversarial' | 'refusing' | None (real API)
    return {"llm_enabled": config.llm_enabled(), "fake": body.get("fake")}


# ---- enquiries and answers ---------------------------------------------------------
@app.get("/enquiries")
def list_enquiries(factory_id: str | None = None, status: str | None = None):
    q, a = "SELECT * FROM enquiries WHERE 1=1", []
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    if status:
        q, a = q + " AND status=?", a + [status]
    return [_j(r, "request", "parse") for r in db.conn().execute(q + " ORDER BY created_at DESC", a)]


@app.get("/enquiries/{enquiry_id}")
def get_enquiry(enquiry_id: str):
    e = enquiries.get(enquiry_id)
    e["answers"] = [dict(r) for r in db.conn().execute("SELECT id, asked_at, asked_by, hold_id FROM answers WHERE enquiry_id=? ORDER BY asked_at", (enquiry_id,))]
    e["holds"] = [dict(r) for r in db.conn().execute("SELECT id, status, promised_date, expires_at, quotation_id, commitment_id FROM holds WHERE enquiry_id=?", (enquiry_id,))]
    return e


@app.post("/enquiries")
def create_enquiry(body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    decide.require(w.role, "ASK")
    return enquiries.create_from_rep(body["factory_id"], body, w.user)


@app.post("/enquiries/{enquiry_id}/clarify")
def clarify(enquiry_id: str, body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    decide.require(w.role, "CLARIFY")
    return enquiries.clarify(enquiry_id, body, w.user)


def _answer(enquiry_id: str, actor: str) -> dict:
    e = enquiries.get(enquiry_id)
    if e["status"] == "NEEDS_CLARIFICATION":
        raise offers.Conflict("this enquiry has open questions: " + "; ".join(q["question"] for q in e["parse"].get("questions", [])))
    if e["status"] in ("COMMITTED", "CLOSED"):
        raise offers.Conflict(f"enquiry is {e['status']}")
    res = run_answer(e["factory_id"], enquiry_id, e["request"], actor)
    return _attach_wording(res, e["request"])


def _attach_wording(res: dict, request: dict) -> dict:
    return res  # wording is attached inside run_answer


@app.post("/enquiries/{enquiry_id}/answer")
def answer(enquiry_id: str, x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    decide.require(w.role, "ASK")
    return _answer(enquiry_id, w.user)


@app.post("/promise-checks")
def promise_check(body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    """A rep's direct question. Creates an enquiry and answers it (with a short hold) in one call."""
    w = who(x_user, x_role)
    decide.require(w.role, "ASK")
    e = enquiries.create_from_rep(body["factory_id"], body, w.user)
    if e["status"] != "READY":
        return e
    return {"enquiry_id": e["enquiry_id"]} | _answer(e["enquiry_id"], w.user)


@app.post("/what-if")
def what_if(body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    """Answer without holding anything."""
    w = who(x_user, x_role)
    req = {k: body.get(k) for k in ("customer_id", "item_id", "qty", "unit", "requested_date")}
    req["unit"] = req["unit"] or "pcs"
    res = run_answer(body["factory_id"], None, req, w.user, kind="WHAT_IF", hold=False)
    return _attach_wording(res, req)


@app.post("/enquiries/{enquiry_id}/override")
def override(enquiry_id: str, body: dict = Body(default={}), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    return offers.request_override(enquiry_id, body, w.user, w.role)


@app.get("/answers")
def list_answers(enquiry_id: str | None = None, factory_id: str | None = None):
    q, a = "SELECT id, enquiry_id, factory_id, kind, asked_at, asked_by, hold_id, wording FROM answers WHERE 1=1", []
    if enquiry_id:
        q, a = q + " AND enquiry_id=?", a + [enquiry_id]
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    return [dict(r) for r in db.conn().execute(q + " ORDER BY asked_at DESC", a)]


@app.get("/answers/{answer_id}")
def get_answer(answer_id: str):
    r = db.conn().execute("SELECT * FROM answers WHERE id=?", (answer_id,)).fetchone()
    if not r:
        raise KeyError(answer_id)
    d = dict(r)
    d.pop("snapshot")
    for f in ("request", "result", "holds_seen"):
        d[f] = json.loads(d[f])
    return d


@app.get("/answers/{answer_id}/replay")
def replay(answer_id: str, verify: bool = True, known_since: bool = True):
    return replaymod.replay(answer_id, verify, known_since)


# ---- holds, offers, commitments ---------------------------------------------------
@app.get("/holds")
def list_holds(factory_id: str | None = None, status: str | None = None):
    q, a = "SELECT id, factory_id, enquiry_id, customer_id, item_id, qty, promised_date, status, expires_at, quotation_id, commitment_id FROM holds WHERE 1=1", []
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    if status:
        q, a = q + " AND status=?", a + [status]
    rows = [dict(r) for r in db.conn().execute(q + " ORDER BY created_at DESC", a)]
    now = clock.now_iso()
    for r in rows:
        r["counts_against_availability"] = r["status"] in holdmod.ACTIVE and r["expires_at"] > now
    return rows


@app.get("/holds/{hold_id}")
def get_hold(hold_id: str):
    h = holdmod.get(hold_id)
    if not h:
        raise KeyError(hold_id)
    return h


@app.post("/holds/{hold_id}/send-offer")
def send_offer(hold_id: str, body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    return offers.send_offer(hold_id, w.user, w.role, body.get("reason", ""))


@app.post("/holds/{hold_id}/accept")
def accept(hold_id: str, body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    return offers.accept(hold_id, w.user, w.role, body.get("reason", ""), body.get("customer_reference"))


@app.post("/holds/{hold_id}/release")
def release(hold_id: str, body: dict = Body(default={}), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    with db.tx() as c:
        holdmod.set_status(c, hold_id, "RELEASED", body.get("reason", f"released by {w.user}"))
    return holdmod.get(hold_id)


@app.get("/commitments")
def list_commitments(factory_id: str | None = None, at_risk: bool | None = None, customer_id: str | None = None):
    q, a = "SELECT * FROM commitments WHERE status='ACTIVE'", []
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    if customer_id:
        q, a = q + " AND customer_id=?", a + [customer_id]
    rows = [_j(r, "projection") for r in db.conn().execute(q + " ORDER BY committed_date", a)]
    if at_risk is not None:
        rows = [r for r in rows if bool((r.get("projection") or {}).get("at_risk")) == at_risk]
    return rows


@app.get("/commitments/{commitment_id}")
def get_commitment(commitment_id: str):
    r = db.conn().execute("SELECT * FROM commitments WHERE id=?", (commitment_id,)).fetchone()
    if not r:
        raise KeyError(commitment_id)
    d = _j(r, "projection")
    d["versions"] = [dict(v) for v in db.conn().execute("SELECT * FROM commitment_versions WHERE commitment_id=? ORDER BY version", (commitment_id,))]
    d["notifications"] = [dict(v) for v in db.conn().execute("SELECT id, kind, status, detected_at, due_at, sent_at, authorised_by FROM notifications WHERE commitment_id=?", (commitment_id,))]
    return d


@app.post("/what-if/expedite")
def expedite(body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    """Shows whose promises would move, and by how much, if one order jumps the queue. Changes nothing."""
    who(x_user, x_role)
    f = body["factory_id"]
    snap = snapmod.take(f)
    m = FactoryModel(snap, clock.now())
    coms = {r["sales_order_id"]: r for r in db.conn().execute("SELECT * FROM commitments WHERE factory_id=? AND status='ACTIVE'", (f,))}
    for so, com in coms.items():
        if so in m.sales_orders:
            m.sales_orders[so]["committed_date"] = com["committed_date"]
    so_id = body.get("sales_order_id")
    if not so_id and body.get("customer_id"):
        cands = sorted([c for c in coms.values() if c["customer_id"] == body["customer_id"]], key=lambda c: c["committed_date"])
        if not cands:
            raise KeyError(body["customer_id"])
        so_id = cands[0]["sales_order_id"]
    res = propmod.expedite(m, so_id, {k: v["id"] for k, v in coms.items()})
    names = {cu["id"]: cu["name"] for cu in snapmod.clients(f).erp.customers()}
    for mv in res["moves"]:
        mv["customer"] = names.get(mv["customer_id"])
    res["decision"] = "None taken. This is a what-if; moving the order needs a planner's recorded decision, and every customer listed would be told."
    with db.tx() as c:
        holdmod.audit(c, f, x_user, "WHAT_IF_EXPEDITE", so_id, res["summary"])
    return res


# ---- change, impact, decisions -------------------------------------------------------
@app.get("/impacts")
def list_impacts(factory_id: str | None = None, status: str | None = None):
    q, a = "SELECT id, factory_id, status, detected_at, decision_id, superseded_by, report FROM impacts WHERE 1=1", []
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    if status:
        q, a = q + " AND status=?", a + [status]
    out = []
    for r in db.conn().execute(q + " ORDER BY detected_at DESC, id DESC", a):
        rep = json.loads(r["report"])
        out.append({k: r[k] for k in ("id", "factory_id", "status", "detected_at", "decision_id", "superseded_by")} |
                   {"at_risk": len(rep["at_risk"]), "proposals": [p["id"] + ":" + p["kind"] for p in rep["proposals"]]})
    return out


@app.get("/impacts/{impact_id}")
def get_impact(impact_id: str):
    return impactmod.get(impact_id)


@app.post("/impacts/{impact_id}/decide")
def decide_impact(impact_id: str, body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    return impactmod.decide_impact(impact_id, body["proposal_id"], w.user, w.role, body.get("reason", ""))


@app.get("/approvals")
def list_approvals(status: str | None = None, factory_id: str | None = None):
    q, a = "SELECT * FROM approvals WHERE 1=1", []
    if status:
        q, a = q + " AND status=?", a + [status]
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    return [_j(r, "payload") for r in db.conn().execute(q + " ORDER BY created_at DESC", a)]


@app.post("/approvals/{approval_id}/decide")
def decide_approval(approval_id: str, body: dict = Body(...), x_user: str | None = Header(None), x_role: str | None = Header(None)):
    w = who(x_user, x_role)
    return offers.decide_approval(approval_id, body["decision"], w.user, w.role, body.get("reason", ""))


@app.get("/notifications")
def list_notifications(factory_id: str | None = None, commitment_id: str | None = None):
    q, a = "SELECT * FROM notifications WHERE 1=1", []
    if factory_id:
        q, a = q + " AND factory_id=?", a + [factory_id]
    if commitment_id:
        q, a = q + " AND commitment_id=?", a + [commitment_id]
    return [_j(r, "view", "email") for r in db.conn().execute(q + " ORDER BY detected_at DESC", a)]


@app.get("/decisions")
def list_decisions(factory_id: str | None = None):
    q, a = "SELECT * FROM decisions", []
    if factory_id:
        q, a = q + " WHERE factory_id=?", [factory_id]
    return [_j(r, "payload") for r in db.conn().execute(q + " ORDER BY decided_at DESC", a)]


@app.get("/likelihood/calibration")
def calibration(factory_id: str):
    cl = snapmod.clients(factory_id)
    f = cl.production.factory()
    cal = FactoryCalendar(f, cl.production.list("calendars"), cl.production.list("lines"))
    return lk.calibration(cl.production.history(), cal, f.get("policies", {}).get("likelihood_prior_strength", 20))


@app.get("/audit")
def audit(factory_id: str | None = None, limit: int = 200):
    q, a = "SELECT * FROM audit", []
    if factory_id:
        q, a = q + " WHERE factory_id=?", [factory_id]
    return [_j(r, "payload") for r in db.conn().execute(q + " ORDER BY id DESC LIMIT ?", a + [limit])]


@app.get("/customers/tokens")
def customer_tokens(factory_id: str):
    """Demo only: the customer-view tokens, so a reviewer can open the customer view."""
    cl = snapmod.clients(factory_id)
    return [{"customer_id": cu["id"], "name": cu["name"], "token": notify.token_for(factory_id, cu["id"])} for cu in cl.erp.customers()]


@app.get("/capacity")
def capacity(factory_id: str, days: int = 21):
    """What is still free to promise: per line and day, the calendar capacity, what work orders use,
    what open offers hold, and what is free; per stocked item, what is free now. Changes nothing."""
    from datetime import timedelta
    from engine.plan.capacity import line_states
    from engine.plan.material import MaterialLedger
    now = clock.now()
    m = FactoryModel(snapmod.take(factory_id), now)
    others = holdmod.active_holds(db.conn(), factory_id, now.isoformat(timespec="seconds"))
    held_cap, held_mat = holdmod.aggregate(others)
    states = line_states(m, held_cap)
    end = m.today + timedelta(days=days)
    lines = {}
    for line_id, st in states.items():
        rf = st["reflow"]
        lines[line_id] = [{"day": d.isoformat(), "capacity": round(rf["capacity"][d], 1), "work_orders": round(rf["capacity"][d] - rf["remaining"][d], 1),
                           "held": round(held_cap.get(line_id, {}).get(d, 0.0), 1), "free": round(st["free"][d], 1)}
                          for d in sorted(st["free"]) if d <= end]
    led = MaterialLedger(m, held_mat)
    material = {i: {"on_hand": s.get("on_hand", 0), "blocked": s.get("blocked", 0), "reserved": s.get("reserved", 0),
                    "held": round(held_mat.get(i, 0.0), 3), "free_now": round(led.available_now(i), 3)} for i, s in m.stock.items()}
    return {"factory_id": factory_id, "as_of": now.isoformat(timespec="seconds"), "open_offers": len(others), "lines": lines, "material": material}


from engine import ui  # noqa: E402  (planner view routes)
ui.mount(app)
