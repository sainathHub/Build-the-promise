"""When the factory changes: find every promise affected, propose what to do, tell
customers what they are entitled to know, and let a person decide."""
from __future__ import annotations

import json
import threading
from datetime import date

from common import clock
from engine import decide, notify
from engine.adapters import clients
from engine.db import db, next_id
from engine.plan import snapshot as snapmod
from engine.plan.capacity import line_states
from engine.plan.model import FactoryModel
from engine.promise import holds as holdmod
from engine.promise.offers import Conflict
from engine.watch import proposals as propmod


def _commitments(c, factory_id: str) -> list[dict]:
    return [dict(r) for r in c.execute("SELECT * FROM commitments WHERE factory_id=? AND status='ACTIVE'", (factory_id,))]


def analyse(factory_id: str, triggers: list[dict], actor: str = "system") -> dict:
    snap = snapmod.take(factory_id)
    now = clock.now()
    m = FactoryModel(snap, now)
    with db.tx() as c:
        coms = _commitments(c, factory_id)
        held = holdmod.active_holds(c, factory_id, now.isoformat(timespec="seconds"))
    held_cap, _ = holdmod.aggregate(held)
    # the engine's committed date is the promise; make the model use it
    for com in coms:
        if com["sales_order_id"] in m.sales_orders:
            m.sales_orders[com["sales_order_id"]]["committed_date"] = com["committed_date"]
    committed_ids = {com["sales_order_id"]: com["id"] for com in coms if com["sales_order_id"] in m.sales_orders}
    by_so = {com["sales_order_id"]: com for com in coms}
    built = propmod.build(m, committed_ids, [], held_cap)
    base = built["base"]
    at_risk = sorted(so for so in committed_ids if base["orders"].get(so, {}).get("at_risk"))
    detected_at = min([t["recorded_at"] for t in triggers] or [clock.now_iso()])
    offers_at_risk = _offers_at_risk(m, held)
    customers = {cu["id"]: cu["name"] for cu in clients(factory_id).erp.customers()}
    with db.tx() as c:
        for so, com_id in committed_ids.items():
            p = base["orders"].get(so)
            if p:
                c.execute("UPDATE commitments SET projection=?, updated_at=? WHERE id=?", (json.dumps(p | {"as_of": clock.now_iso()}), clock.now_iso(), com_id))
        prev = c.execute("SELECT * FROM impacts WHERE factory_id=? AND status='OPEN' ORDER BY detected_at DESC LIMIT 1", (factory_id,)).fetchone()
        signature = [(so, base["orders"][so]["delivery"]) for so in at_risk]
        if prev and json.loads(prev["report"]).get("signature") == [list(x) for x in signature]:
            return {"impact_id": prev["id"], "status": "UNCHANGED", "at_risk": len(at_risk)}
        recovered = []
        if prev:
            prev_risk = {r["sales_order_id"] for r in json.loads(prev["report"])["at_risk"]}
            recovered = sorted(prev_risk - set(at_risk))
    if not at_risk:
        with db.tx() as c:
            if prev:
                c.execute("UPDATE impacts SET status='RESOLVED' WHERE id=?", (prev["id"],))
            _back_on_track(c, factory_id, m, [by_so[so] for so in recovered if so in by_so], detected_at)
        notify.send_due(factory_id)
        return {"impact_id": None, "status": "NO_RISK", "recovered": recovered, "offers_at_risk": offers_at_risk}
    built = propmod.build(m, committed_ids, at_risk, held_cap)
    report = {
        "factory_id": factory_id, "signature": signature, "detected_at": detected_at,
        "triggers": [{"source": t["source_system"], "type": t["type"], "occurred_at": t["occurred_at"], "recorded_at": t["recorded_at"],
                      "payload": t["payload"]} for t in triggers],
        "at_risk": [{"sales_order_id": so, "commitment_id": committed_ids[so], "customer_id": by_so[so]["customer_id"],
                     "customer": customers.get(by_so[so]["customer_id"]), "item": m.item_name(by_so[so]["item_id"]), "qty": by_so[so]["qty"],
                     **{k: base["orders"][so][k] for k in ("committed", "delivery", "late_by_working_days", "p_on_time", "lines",
                                                           "material_delay_working_days", "material_short")}} for so in at_risk],
        "proposals": built["proposals"], "offers_at_risk": offers_at_risk,
    }
    with db.tx() as c:
        iid = next_id(c, "IMP")
        c.execute("INSERT INTO impacts(id, factory_id, status, trigger_events, detected_at, report, snapshot) VALUES (?,?,?,?,?,?,?)",
                  (iid, factory_id, "OPEN", json.dumps(report["triggers"]), detected_at, json.dumps(report, default=str), snapmod.pack(snap)))
        if prev:
            c.execute("UPDATE impacts SET status='SUPERSEDED', superseded_by=? WHERE id=?", (iid, prev["id"]))
        rule = "AUTO_NOTIFY_UNDER_REVIEW" if "AUTO_NOTIFY_UNDER_REVIEW" in m.policies.get("pre_approved_rules", []) else None
        for so in at_risk:
            com = by_so[so]
            facts = {"customer_id": com["customer_id"], "ref": so, "product": m.item_name(com["item_id"]), "qty": f"{com['qty']:g}",
                     "unit": com["unit"], "date": com["committed_date"], "as_of": clock.now_iso()}
            view, email = notify.build("UNDER_REVIEW", facts)
            view["qty"] = com["qty"]
            notify.enqueue(c, factory_id, com["customer_id"], com["id"], "UNDER_REVIEW", f"review:{com['id']}:{com['risk_episode']}",
                           detected_at, f"rule:{rule}" if rule else None, view, email)
        _back_on_track(c, factory_id, m, [by_so[so] for so in recovered if so in by_so], detected_at)
        holdmod.audit(c, factory_id, actor, "IMPACT_DETECTED", iid, {"at_risk": at_risk, "triggers": len(triggers)})
    notify.send_due(factory_id)
    return {"impact_id": iid, "status": "OPEN", "at_risk": at_risk, "proposals": [p["id"] for p in built["proposals"]]}


def _back_on_track(c, factory_id, m, coms, detected_at):
    for com in coms:
        notified = c.execute("SELECT 1 FROM notifications WHERE dedup_key=? AND status='SENT'", (f"review:{com['id']}:{com['risk_episode']}",)).fetchone()
        c.execute("UPDATE commitments SET risk_episode=risk_episode+1 WHERE id=?", (com["id"],))
        if notified:
            facts = {"customer_id": com["customer_id"], "ref": com["sales_order_id"], "product": m.item_name(com["item_id"]),
                     "qty": f"{com['qty']:g}", "unit": com["unit"], "date": com["committed_date"], "as_of": clock.now_iso()}
            view, email = notify.build("BACK_ON_TRACK", facts)
            view["qty"] = com["qty"]
            rule = "AUTO_NOTIFY_UNDER_REVIEW" if "AUTO_NOTIFY_UNDER_REVIEW" in m.policies.get("pre_approved_rules", []) else None
            notify.enqueue(c, factory_id, com["customer_id"], com["id"], "BACK_ON_TRACK", f"ontrack:{com['id']}:{com['risk_episode']}",
                           detected_at, f"rule:{rule}" if rule else None, view, email)


def _offers_at_risk(m: FactoryModel, held: list[dict]) -> list[dict]:
    """Open offers whose held capacity no longer exists (e.g. the line went down)."""
    bare = line_states(m, {})
    out = []
    totals: dict = {}
    for h in held:
        for x in h["capacity"]:
            k = (x["line_id"], x["day"])
            totals[k] = totals.get(k, 0) + x["minutes"]
    short = {k for k, v in totals.items() if v > bare[k[0]]["free"].get(date.fromisoformat(k[1]), 0) + 1}
    for h in held:
        days = sorted({f"{x['line_id']} {x['day']}" for x in h["capacity"] if (x["line_id"], x["day"]) in short})
        if days:
            out.append({"hold_id": h["id"], "enquiry_id": h["enquiry_id"], "status": h["status"], "lost_capacity_on": days,
                        "action": "Answer the enquiry again before the customer accepts."})
    return out


def get(impact_id: str) -> dict:
    r = db.conn().execute("SELECT * FROM impacts WHERE id=?", (impact_id,)).fetchone()
    if not r:
        raise KeyError(impact_id)
    out = dict(r)
    out.pop("snapshot")
    out["report"] = json.loads(out["report"])
    out["trigger_events"] = json.loads(out["trigger_events"])
    return out


def decide_impact(impact_id: str, proposal_id: str, actor: str, role: str, reason: str) -> dict:
    """A person picks a proposal. Only now does production change and do committed dates move."""
    decide.require(role, "PRODUCTION_CHANGE")
    imp = get(impact_id)
    if imp["status"] != "OPEN":
        raise Conflict(f"impact {impact_id} is {imp['status']}" + (f"; see {imp['superseded_by']}" if imp.get("superseded_by") else ""))
    prop = next((p for p in imp["report"]["proposals"] if p["id"] == proposal_id), None)
    if not prop:
        raise KeyError(proposal_id)
    f = imp["factory_id"]
    cl = clients(f)
    with db.tx() as c:
        cur = c.execute("SELECT status FROM impacts WHERE id=?", (impact_id,)).fetchone()
        if cur["status"] != "OPEN":
            raise Conflict(f"impact {impact_id} is {cur['status']}")
        did = decide.record(c, f, "PRODUCTION_CHANGE", impact_id, actor, role, proposal_id, reason,
                            {"proposal": prop["kind"], "action": prop["action"], "cost": prop["cost"]})
        c.execute("UPDATE impacts SET status='DECIDED', decision_id=? WHERE id=?", (did, impact_id))
    for o in prop["changes"]["overtime"]:
        cl.production.apply_overtime({"line_id": o["line_id"], "day": o["day"], "minutes": o["minutes"], "cost_per_hour": o["cost_per_hour"],
                                      "decision_ref": did, "source": "engine"}, key=o["id"])
    for wid, ch in prop["changes"]["work_orders"].items():
        body = {"segments": ch["segments"], "source": "engine"}
        if ch.get("line_id"):
            body["line_id"] = ch["line_id"]
        cl.production.update_work_order(wid, body, key=f"{did}:{wid}")
    snap = snapmod.take(f)
    m = FactoryModel(snap, clock.now())
    changed = []
    with db.tx() as c:
        coms = {x["sales_order_id"]: x for x in _commitments(c, f)}
        for so, com in coms.items():
            if so in m.sales_orders:
                m.sales_orders[so]["committed_date"] = com["committed_date"]
        from engine.watch.projection import project
        proj = project(m)
        for so, p in proj["orders"].items():
            com = coms.get(so)
            if not com or not p["delivery"] or p["delivery"] <= com["committed_date"]:
                continue
            ver = c.execute("SELECT MAX(version) FROM commitment_versions WHERE commitment_id=?", (com["id"],)).fetchone()[0] or 0
            c.execute("INSERT INTO commitment_versions VALUES (?,?,?,?,?,?)",
                      (com["id"], ver + 1, p["delivery"], f"{prop['kind']} decided on {impact_id}", did, clock.now_iso()))
            c.execute("UPDATE commitments SET committed_date=?, updated_at=?, risk_episode=risk_episode+1 WHERE id=?",
                      (p["delivery"], clock.now_iso(), com["id"]))
            facts = {"customer_id": com["customer_id"], "ref": so, "product": m.item_name(com["item_id"]), "qty": f"{com['qty']:g}",
                     "unit": com["unit"], "date": p["delivery"], "previous": com["committed_date"], "as_of": clock.now_iso()}
            view, email = notify.build("DATE_CHANGED", facts)
            view["qty"] = com["qty"]
            notify.enqueue(c, f, com["customer_id"], com["id"], "DATE_CHANGED", f"changed:{com['id']}:{ver + 1}", clock.now_iso(),
                           f"decision:{did}", view, email)
            changed.append({"commitment_id": com["id"], "sales_order_id": so, "from": com["committed_date"], "to": p["delivery"]})
        protected = [coms[so] for so in prop["protects"] if so in coms]
        _back_on_track(c, f, m, protected, clock.now_iso())
    for ch in changed:
        cl.erp.update_sales_order(ch["sales_order_id"], {"committed_date": ch["to"], "source": "engine"})
    notify.send_due(f)
    return {"impact_id": impact_id, "decision_id": did, "applied": prop["kind"], "work_orders_changed": len(prop["changes"]["work_orders"]),
            "overtime_applied": len(prop["changes"]["overtime"]), "committed_dates_changed": changed}


# ---------------------------------------------------------------------------
RELEVANT = {"production": {"DOWNTIME_ADDED", "WORK_ORDER_LATE", "WORK_ORDER_UPDATED", "WORK_ORDER_CREATED", "WORK_ORDER_COMPLETED", "OVERTIME_APPLIED"},
            "erp": {"STOCK_MOVED", "SALES_ORDER_CREATED", "SALES_ORDER_UPDATED", "PURCHASE_ORDER_UPDATED"}}
_locks: dict[str, threading.Lock] = {}


def tick(factory_id: str) -> dict:
    """One pass of the watcher: mail in, changes in, expiry, impact, notifications out."""
    from engine.interpret import enquiries
    from engine.promise.answer import run_answer
    from engine.registry import import_order
    lock = _locks.setdefault(factory_id, threading.Lock())
    with lock:
        cl = clients(factory_id)
        out = {"messages": [], "triggers": 0, "expired": [], "impact": None}
        cur = {r["source"]: r["last_seq"] for r in db.conn().execute("SELECT source, last_seq FROM cursors WHERE factory_id=?", (factory_id,))}
        ev = cl.mailbox.events(cur.get("mailbox", 0))["events"]
        for e in ev:
            if e["type"] == "MESSAGE_RECEIVED":
                r = enquiries.ingest_message(factory_id, e["payload"]["message_id"])
                if r.get("outcome") in ("CREATED", "CLARIFICATION_REPLY") and r.get("status") == "READY":
                    enq = enquiries.get(r["enquiry_id"])
                    ans = run_answer(factory_id, enq["id"], enq["request"], "system")
                    r["answer_id"] = ans["answer_id"]
                out["messages"].append(r | {"message_id": e["payload"]["message_id"]})
            _cursor(factory_id, "mailbox", e["seq"])
        triggers = []
        for src in ("production", "erp"):
            client = getattr(cl, src)
            for e in client.events(cur.get(src, 0))["events"]:
                if e["source"] not in ("engine", "import") and e["type"] in RELEVANT[src]:
                    triggers.append(e | {"source_system": src})
                    if e["type"] == "SALES_ORDER_CREATED":
                        so = cl.erp.sales_order(e["payload"]["id"])
                        if so:
                            with db.tx() as c:
                                import_order(c, factory_id, so, "ERP_NEW")
                _cursor(factory_id, src, e["seq"])
        out["expired"] = holdmod.expire_due(factory_id)
        out["triggers"] = len(triggers)
        if triggers:
            out["impact"] = analyse(factory_id, triggers)
        out["sent"] = notify.send_due(factory_id)
        cl.feed.heartbeat()
        return out


def _cursor(factory_id: str, source: str, seq: int) -> None:
    with db.tx() as c:
        c.execute("INSERT INTO cursors VALUES (?,?,?) ON CONFLICT(factory_id, source) DO UPDATE SET last_seq=MAX(last_seq, excluded.last_seq)",
                  (factory_id, source, seq))
