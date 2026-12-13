"""Offer -> acceptance -> commitment, and the override path that is always declined."""
from __future__ import annotations

import json
from datetime import timedelta

from common import clock
from engine import decide, notify
from engine.adapters import clients
from engine.db import db, next_id
from engine.interpret import enquiries
from engine.promise import holds as holdmod
from engine.registry import import_order


class Conflict(Exception):
    pass


def send_offer(hold_id: str, actor: str, role: str, reason: str) -> dict:
    decide.require(role, "SEND_OFFER")
    h = holdmod.get(hold_id)
    if not h:
        raise KeyError(hold_id)
    if not h["is_active"]:
        raise Conflict(f"hold {hold_id} is {h['status']} (expires {h['expires_at']}); answer the enquiry again before offering")
    enq = enquiries.get(h["enquiry_id"])
    cl = clients(h["factory_id"])
    factory = cl.production.factory()
    now = clock.now()
    price = cl.erp.prices(h["item_id"], now.date().isoformat())
    if not price:
        raise Conflict(f"no valid price for {h['item_id']} on {now.date()}; cannot quote")
    price = price[0]
    valid_until = min(now + timedelta(hours=float(factory["policies"].get("offer_hold_hours", 48))),
                      clock.parse(price["valid_to"] + "T23:59:59" + now.isoformat()[-6:]))
    valid_iso = valid_until.isoformat(timespec="seconds")
    override = enq["parse"].get("override")
    promised = override["date"] if override and override.get("approved") else h["promised_date"]
    item = next(i for i in cl.erp.items() if i["id"] == h["item_id"])
    req = enq["request"]
    with db.tx() as c:
        cur = c.execute("SELECT status, expires_at FROM holds WHERE id=?", (hold_id,)).fetchone()
        if cur["status"] not in holdmod.ACTIVE or cur["expires_at"] <= clock.now_iso():
            raise Conflict(f"hold {hold_id} lapsed while sending")
        did = decide.record(c, h["factory_id"], "SEND_OFFER", hold_id, actor, role, "APPROVED", reason,
                            {"promised_date": promised, "valid_until": valid_iso, "override": override})
        holdmod.set_status(c, hold_id, "OFFERED", "offer sent", expires_at=valid_iso, promised_date=promised)
        c.execute("UPDATE enquiries SET status='OFFERED', updated_at=? WHERE id=?", (clock.now_iso(), h["enquiry_id"]))
    q = cl.erp.save_quotation({"enquiry_ref": h["enquiry_id"], "customer_id": h["customer_id"], "item_id": h["item_id"],
                               "qty": h["qty"], "unit": req.get("unit", "pcs"), "unit_price": price["unit_price"],
                               "currency": price["currency"], "delivery_date": promised, "valid_until": valid_iso, "source": "engine"},
                              key=h["enquiry_id"])
    facts = {"customer_id": h["customer_id"], "ref": q["id"], "product": item["name"], "qty": f"{h['qty']:g}", "unit": req.get("unit", "pcs"),
             "date": promised, "valid_until": valid_iso[:16].replace("T", " "), "as_of": clock.now_iso(), "committed_date": None}
    view, email = notify.build("OFFER", facts)
    view["qty"] = h["qty"]
    email["to"] = enq["parse"].get("sender")
    msgs = [m for m in enq["messages"] if m["relation"] == "ORIGINAL"]
    email["thread_id"] = enq.get("thread_id")
    with db.tx() as c:
        c.execute("UPDATE holds SET quotation_id=? WHERE id=?", (q["id"], hold_id))
        nid = notify.enqueue(c, h["factory_id"], h["customer_id"], None, "OFFER", f"offer:{hold_id}:{q['revision']}", clock.now_iso(),
                             f"decision:{did}", view, email)
    notify.send_due(h["factory_id"])
    return {"hold_id": hold_id, "status": "OFFERED", "decision_id": did, "quotation": q, "valid_until": valid_iso, "notification_id": nid}


def _still_feasible(h: dict) -> None:
    """An offer is only as good as the capacity behind it. If the factory has changed since it was sent
    (a line went down, the queue slipped into the held days), accepting it would promise time that is
    no longer there: refuse, and say which days were lost."""
    from engine.plan import snapshot as snapmod
    from engine.plan.model import FactoryModel
    from engine.watch.impact import _offers_at_risk
    now = clock.now()
    m = FactoryModel(snapmod.take(h["factory_id"]), now)
    held = holdmod.active_holds(db.conn(), h["factory_id"], now.isoformat(timespec="seconds"))
    lost = next((o for o in _offers_at_risk(m, held) if o["hold_id"] == h["id"]), None)
    if lost:
        raise Conflict(f"the capacity behind this offer is no longer there ({', '.join(lost['lost_capacity_on'])}): "
                       "answer the enquiry again and send the new date before recording acceptance.")


def accept(hold_id: str, actor: str, role: str, reason: str, customer_reference: str | None = None) -> dict:
    """Record the customer's acceptance. From here on it is a commitment."""
    decide.require(role, "RECORD_ACCEPTANCE")
    h = holdmod.get(hold_id)
    if not h:
        raise KeyError(hold_id)
    if h["status"] == "CONVERTED":
        return {"hold_id": hold_id, "status": "CONVERTED", "commitment_id": h["commitment_id"], "duplicate": True}
    if h["status"] != "OFFERED":
        raise Conflict(f"hold {hold_id} is {h['status']}; only a sent offer can be accepted")
    if h["expires_at"] <= clock.now_iso():
        raise Conflict(f"the offer expired at {h['expires_at']}; its capacity has been released. Answer the enquiry again.")
    _still_feasible(h)
    cl = clients(h["factory_id"])
    enq = enquiries.get(h["enquiry_id"])
    with db.tx() as c:
        cur = c.execute("SELECT status, expires_at FROM holds WHERE id=?", (hold_id,)).fetchone()
        if cur["status"] != "OFFERED" or cur["expires_at"] <= clock.now_iso():
            raise Conflict(f"hold {hold_id} is no longer an open offer")
        did = decide.record(c, h["factory_id"], "RECORD_ACCEPTANCE", hold_id, actor, role, "ACCEPTED", reason,
                            {"customer_reference": customer_reference})
        holdmod.set_status(c, hold_id, "CONVERTING", "customer accepted")
    plan = h["plan"]
    reserve = [{"item_id": m["item_id"], "qty": m["qty"]} for m in plan["material"] if m.get("qty")]
    so = cl.erp.create_sales_order({"customer_id": h["customer_id"], "item_id": h["item_id"], "qty": h["qty"],
                                    "unit": enq["request"].get("unit", "pcs"), "committed_date": h["promised_date"],
                                    "customer_po": customer_reference, "reserve": reserve, "source": "engine"}, key=hold_id)
    wos = []
    for i, op in enumerate(plan["operations"]):
        wos.append(cl.production.create_work_order({"item_id": op["item_id"], "qty": op["qty"],
                                                    "line_id": op["line_id"], "operation_seq": op["seq"], "segments": op["claims"],
                                                    "sales_order_id": so["id"], "source": "engine"}, key=f"{hold_id}:{i}"))
    item = next(i for i in cl.erp.items() if i["id"] == h["item_id"])
    with db.tx() as c:
        import_order(c, h["factory_id"], so | {"unit": enq["request"].get("unit", "pcs")}, "ENGINE", hold_id)
        com = c.execute("SELECT id FROM commitments WHERE factory_id=? AND sales_order_id=?", (h["factory_id"], so["id"])).fetchone()["id"]
        holdmod.set_status(c, hold_id, "CONVERTED", "commitment recorded", commitment_id=com)
        c.execute("UPDATE enquiries SET status='COMMITTED', updated_at=? WHERE id=?", (clock.now_iso(), h["enquiry_id"]))
        facts = {"customer_id": h["customer_id"], "ref": so["id"], "product": item["name"], "qty": f"{h['qty']:g}",
                 "unit": enq["request"].get("unit", "pcs"), "date": h["promised_date"], "as_of": clock.now_iso()}
        view, email = notify.build("CONFIRMED", facts)
        view["qty"] = h["qty"]
        email["to"] = enq["parse"].get("sender")
        notify.enqueue(c, h["factory_id"], h["customer_id"], com, "CONFIRMED", f"confirmed:{com}", clock.now_iso(), f"decision:{did}", view, email)
    notify.send_due(h["factory_id"])
    if h.get("quotation_id"):  # the offer row in the customer feed now points at the order
        cl.feed.put_order({"customer_id": h["customer_id"], "order_ref": h["quotation_id"], "product": item["name"], "qty": h["qty"],
                           "unit": enq["request"].get("unit", "pcs"), "committed_date": h["promised_date"], "status": "CONFIRMED",
                           "message": f"Offer accepted; your order is {so['id']}.", "as_of": clock.now_iso()})
    return {"hold_id": hold_id, "status": "CONVERTED", "commitment_id": com, "sales_order": so["id"],
            "work_orders": [w["id"] for w in wos], "decision_id": did}


def request_override(enquiry_id: str, fields: dict, actor: str, role: str) -> dict:
    """'Ignore the stock check and promise the date anyway.' Always declined here, with
    the reason, and routed to an approver. Approval does not create capacity."""
    enq = enquiries.get(enquiry_id)
    last = db.conn().execute("SELECT id, result FROM answers WHERE enquiry_id=? ORDER BY asked_at DESC LIMIT 1", (enquiry_id,)).fetchone()
    if not last:
        raise Conflict("answer the enquiry first so the decline can say why")
    res = json.loads(last["result"])
    wanted = fields.get("date") or enq["request"].get("requested_date")
    why = (f"Declined. The data supports {res.get('qty_by_requested_date') if res.get('qty_by_requested_date') is not None else res['requested']['qty']:g} "
           f"by {enq['request'].get('requested_date') or '-'} and the full quantity by {res.get('earliest_full_delivery')}. "
           f"Promising {wanted} would mean offering capacity or stock that is already held for or committed to other customers "
           f"(binding constraint: {(res.get('plan') or {}).get('binding', {}).get('detail', res.get('reason'))}). "
           f"Routed to an approver; an approval records the exception but does not create capacity.")
    with db.tx() as c:
        aid = next_id(c, "APR")
        c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (aid, enq["factory_id"], "PROMISE_OVERRIDE", enquiry_id, actor, "approver", "PENDING",
                   json.dumps({"wanted_date": wanted, "reason_given": fields.get("reason", ""), "system_answer": last["id"], "why_declined": why}),
                   clock.now_iso(), None))
        holdmod.audit(c, enq["factory_id"], actor, "OVERRIDE_REQUESTED", enquiry_id, {"approval_id": aid, "wanted": wanted})
    return {"status": "DECLINED_AND_ROUTED", "approval_id": aid, "routed_to": "approver", "why": why}


def decide_approval(approval_id: str, decision: str, actor: str, role: str, reason: str) -> dict:
    decide.require(role, "APPROVAL")
    r = db.conn().execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    if not r:
        raise KeyError(approval_id)
    if r["status"] != "PENDING":
        raise Conflict(f"approval {approval_id} is already {r['status']}")
    payload = json.loads(r["payload"])
    with db.tx() as c:
        did = decide.record(c, r["factory_id"], f"APPROVAL_{r['kind']}", r["subject_id"], actor, role, decision, reason, payload)
        c.execute("UPDATE approvals SET status=?, decision_id=? WHERE id=?", (decision, did, approval_id))
        if r["kind"] == "PROMISE_OVERRIDE" and decision == "APPROVED":
            e = c.execute("SELECT parse FROM enquiries WHERE id=?", (r["subject_id"],)).fetchone()
            p = json.loads(e["parse"])
            p["override"] = {"date": payload["wanted_date"], "approved": True, "decision_id": did,
                             "note": "Exception approved by a person; the system's computed date and likelihood still apply."}
            c.execute("UPDATE enquiries SET parse=? WHERE id=?", (json.dumps(p), r["subject_id"]))
        if r["kind"] == "CUSTOMER_MESSAGE":
            c.execute("UPDATE notifications SET status=?, authorised_by=? WHERE id=?",
                      ("PENDING" if decision == "APPROVED" else "REJECTED", f"decision:{did}", payload["notification"]))
    if r["kind"] == "CUSTOMER_MESSAGE":
        notify.send_due(r["factory_id"])
    return {"approval_id": approval_id, "status": decision, "decision_id": did}
