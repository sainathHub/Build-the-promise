"""'Can we promise this?' computed from data only.

compute_answer() is pure: the same snapshot, holds and request always give the same
dates, quantities and likelihoods. That is what Rule 1 and replay rely on.
"""
from __future__ import annotations

import json
import math
from collections import defaultdict
from datetime import date, timedelta

from common import clock
from engine.config import ALGORITHM_VERSION, LIKELIHOOD_VERSION
from engine.db import db, next_id
from engine.likelihood import model as lk
from engine.plan import snapshot as snapmod
from engine.plan.capacity import line_states
from engine.plan.material import MaterialLedger
from engine.plan.model import FactoryModel
from engine.plan.scheduler import copy_states, try_plan
from engine.promise import holds as holdmod


def _base(m: FactoryModel, item_id: str, qty: float, unit: str) -> float:
    su = m.items[item_id].get("sales_uom") or {"uom": "pcs", "pieces_per_uom": 1}
    return qty * su["pieces_per_uom"] if unit == su["uom"] and su["pieces_per_uom"] != 1 else qty


def compute_answer(m: FactoryModel, states: dict, ledger: MaterialLedger, req: dict, other_holds: list[dict]) -> dict:
    item_id, qty, unit = req["item_id"], float(req["qty"]), req["unit"]
    base_qty = _base(m, item_id, qty, unit)
    per_unit = base_qty / qty if qty else 1
    rd = date.fromisoformat(req["requested_date"]) if req.get("requested_date") else None
    full, _, _ = try_plan(m, states, ledger, item_id, base_qty)
    res: dict = {"item_id": item_id, "item_name": m.item_name(item_id), "requested": {"qty": qty, "unit": unit, "date": req.get("requested_date")},
                 "base_qty": base_qty, "algorithm_version": ALGORITHM_VERSION, "computed_for": m.now.isoformat(timespec="seconds")}
    if "infeasible" in full:
        res.update(status="CANNOT_PROMISE", reason=full["infeasible"], plan=None, likelihood=None,
                   basis=[f"No feasible plan within the {m.policies.get('horizon_days', 120)}-day horizon: {full['infeasible']}."],
                   what_would_change_it=["More capacity or a confirmed purchase for the missing material."], price_of_yes=[])
        return res
    delivery = date.fromisoformat(full["delivery_date"])
    can_meet = rd is not None and delivery <= rd
    # quantity that can be delivered by the requested date
    if rd is None or can_meet:
        qty_by_rd = qty if rd else None
    else:
        lo, hi = 0, int(qty)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            p, _, _ = try_plan(m, states, ledger, item_id, mid * per_unit)
            if "infeasible" not in p and date.fromisoformat(p["delivery_date"]) <= rd:
                lo = mid
            else:
                hi = mid - 1
        qty_by_rd = lo
    offered = rd if can_meet else delivery
    chain = full["risk_chain_lines"]
    slack = m.cal.working_days_between(delivery, offered)
    p_offered = lk.prob_within(m.likelihood, chain, slack)
    p_earliest = lk.prob_within(m.likelihood, chain, 0)
    p_requested = lk.prob_within(m.likelihood, chain, m.cal.working_days_between(delivery, rd)) if rd else None
    res.update({
        "status": "CAN_PROMISE" if can_meet else ("CAN_PROMISE_LATER" if rd else "CAN_PROMISE"),
        "can_meet_requested_date": can_meet if rd else None,
        "earliest_full_delivery": full["delivery_date"],
        "production_finish": full["production_finish"],
        "qty_by_requested_date": qty_by_rd,
        "offer": {"qty": qty, "unit": unit, "delivery_date": offered.isoformat()},
        "likelihood": {"offered_date": round(p_offered, 3), "earliest_date": p_earliest,
                       "requested_date": p_requested, "slack_working_days": slack,
                       "lines": chain, "sample_size": lk.sample_size(m.likelihood, chain),
                       "method": LIKELIHOOD_VERSION, "event": "complete quantity delivered on or before the offered date"},
        "plan": full,
    })
    res["basis"] = _basis(m, full, res)
    res["what_would_change_it"] = _sensitivity(m, states, ledger, req, base_qty, full, res, other_holds)
    res["price_of_yes"] = _price_of_yes(m, states, ledger, full)
    return res


def _basis(m: FactoryModel, plan: dict, res: dict) -> list[str]:
    out = []
    for mt in plan["material"]:
        src = ", ".join(f"{s['qty']:g} from stock" if s["type"] == "stock" else
                        (f"{s['qty']:g} from {s['po_id']} (usable {s['usable_from']}{', overdue' if s.get('overdue') else ''})"
                         if s["type"] == "purchase_order" else f"{s['qty']:g} from a new purchase ({s['assumed_lead_days']} day lead time)")
                        for s in mt.get("sources", []))
        made = sum(o["qty"] for o in plan["operations"] if o["item_id"] == mt["item_id"] and o["seq"] == 1)
        if made:
            out.append(f"{m.item_name(mt['item_id'])}: need {mt['qty'] + made:g}: {src}, {made:g} made (below).")
        else:
            out.append(f"{m.item_name(mt['item_id'])}: need {mt['qty']:g}, {src or 'n/a'}; usable from {mt['date']}.")
    for op in plan["operations"]:
        days = f"{op['start']} to {op['finish']}" if op["start"] != op["finish"] else op["start"]
        alt = "; ".join(f"{m.line_name(a['line_id'])} would finish {a['finish'] or 'outside horizon'}" for a in op["alternatives"])
        out.append(f"{op['name'].title()} of {m.item_name(op['item_id'])}: {op['minutes']:g} min on {m.line_name(op['line_id'])}, {days}"
                   + (f" (alternative: {alt})" if alt else "") + ".")
    b = plan["binding"]
    out.append(f"Binding constraint: {b['type']} ({b['detail']}).")
    out.append(f"Production finishes {plan['production_finish']}; dispatch takes {m.dispatch_days} working day(s); delivery {plan['delivery_date']}.")
    lk_ = res["likelihood"]
    out.append(f"Likelihood {lk_['offered_date']:.0%} that the full quantity is delivered by {res['offer']['delivery_date']}: "
               f"{lk_['slack_working_days']} working day(s) of slack against the delay history of "
               + ", ".join(f"{m.line_name(l)} ({n} jobs)" for l, n in lk_["sample_size"].items()) + ".")
    return out


def _replan(m, states, ledger, item_id, qty):
    p, _, _ = try_plan(m, states, ledger, item_id, qty)
    return None if "infeasible" in p else p["delivery_date"]


def _sensitivity(m, states, ledger, req, base_qty, plan, res, other_holds) -> list[str]:
    out = []
    rd = req.get("requested_date")
    item_id = req["item_id"]
    if rd and not res["can_meet_requested_date"]:
        out.append(f"Asking for {res['qty_by_requested_date']:g} {req['unit']} instead of {req['qty']:g} would meet {rd}.")
    elif rd:
        out.append(f"{res['likelihood']['slack_working_days']} working day(s) of slack before {rd}; a delay longer than that misses it.")
    # a purchase order arriving late
    for mt in plan["material"]:
        for s in mt.get("sources", []):
            if s["type"] == "purchase_order":
                lg = ledger.copy()
                lg.receipts = {k: [dict(r) for r in v] for k, v in ledger.receipts.items()}
                for r in lg.receipts.get(mt["item_id"], []):
                    if r["po_id"] == s["po_id"]:
                        r["usable"] = m.cal.add_working_days(r["usable"], 3)
                lg.receipts[mt["item_id"]].sort(key=lambda r: r["usable"])
                nd = _replan(m, states, lg, item_id, base_qty)
                out.append(f"If {s['po_id']} ({m.item_name(mt['item_id'])}) arrives 3 working days late, delivery moves to {nd or 'outside the horizon'}.")
            if s["type"] == "new_purchase":
                out.append(f"Depends on a new purchase of {s['qty']:g} {m.item_name(mt['item_id'])} that is not yet ordered.")
    # one day of capacity lost on the line doing the final operation
    last = plan["operations"][-1]
    st = copy_states(states)
    first_day = date.fromisoformat(last["claims"][0]["day"])
    st[last["line_id"]]["free"][first_day] = 0.0
    nd = _replan(m, st, ledger, item_id, base_qty)
    if nd == plan["delivery_date"]:
        out.append(f"If {m.line_name(last['line_id'])} loses {first_day.isoformat()}, delivery is unchanged ({nd}): the work fits elsewhere.")
    else:
        out.append(f"If {m.line_name(last['line_id'])} loses {first_day.isoformat()}, delivery moves to {nd or 'outside the horizon'}.")
    # other open offers on the same lines lapsing
    lines = {o["line_id"] for o in plan["operations"]}
    rel = [h for h in other_holds if any(x["line_id"] in lines for x in h["capacity"])]
    if rel:
        st = copy_states(states)
        for h in rel:
            for x in h["capacity"]:
                if x["line_id"] in st:
                    dd = date.fromisoformat(x["day"])
                    st[x["line_id"]]["free"][dd] = st[x["line_id"]]["free"].get(dd, 0) + x["minutes"]
        nd = _replan(m, st, ledger, item_id, base_qty)
        exp = min(h["expires_at"] for h in rel)
        out.append(f"{len(rel)} open offer(s) to other customers hold capacity on these lines (first expiry {exp[:16]}); "
                   f"if they lapse, the earliest delivery would be {nd}.")
    return out


def _price_of_yes(m, states, ledger, plan) -> list[str]:
    out = []
    by_line = defaultdict(lambda: [0.0, set()])
    for op in plan["operations"]:
        for c in op["claims"]:
            by_line[op["line_id"]][0] += c["minutes"]
            by_line[op["line_id"]][1].add(c["day"])
    for ln, (mins, days) in by_line.items():
        lo, hi = min(days), max(days)
        start = date.fromisoformat(lo) - timedelta(days=date.fromisoformat(lo).weekday())
        end = date.fromisoformat(hi) + timedelta(days=6 - date.fromisoformat(hi).weekday())
        free = sum(v for k, v in states[ln]["free"].items() if start <= k <= end)
        out.append(f"Uses {mins:,.0f} of {free:,.0f} free minutes on {m.line_name(ln)} in the week(s) {start.isoformat()} to {end.isoformat()}; "
                   f"anyone asking after this gets what is left.")
    for mt in plan["material"]:
        if mt.get("qty") and mt["status"] == "IN_STOCK":
            avail = ledger.available_now(mt["item_id"])
            if avail > 0 and mt["qty"] / avail > 0.5:
                out.append(f"Takes {mt['qty']:g} of the {avail:g} free {m.item_name(mt['item_id'])}.")
    return out


# ---------------------------------------------------------------------------
def previous_promise_check(c, factory_id: str, customer_id: str | None, item_id: str, claim: dict | None) -> dict | None:
    if not claim or not claim.get("date"):
        return None
    rows = c.execute("SELECT id, promised_date, status FROM holds WHERE factory_id=? AND customer_id=? AND item_id=? AND status != 'RELEASED'",
                     (factory_id, customer_id, item_id)).fetchall()
    match = [dict(r) for r in rows if r["promised_date"] == claim["date"]]
    com = c.execute("SELECT id, committed_date FROM commitments WHERE factory_id=? AND customer_id=? AND item_id=?",
                    (factory_id, customer_id, item_id)).fetchall()
    match += [dict(r) for r in com if r["committed_date"] == claim["date"]]
    return {"claim": claim, "verified": bool(match), "records": match,
            "note": ("A matching offer or commitment exists." if match else
                     f"No offer or commitment for {claim['date']} exists in this system. Treat it as unverified; do not repeat it to the customer as a promise.")}


def run_answer(factory_id: str, enquiry_id: str | None, request: dict, actor: str, kind: str = "ENQUIRY",
               hold: bool = True, snap: dict | None = None) -> dict:
    """Answer and (for a real enquiry) atomically take a provisional hold.

    The snapshot is fetched first; the hold check and claim happen inside one
    BEGIN IMMEDIATE transaction, so two simultaneous requests are serialized and
    the second one sees the first one's hold.
    """
    snap = snap or snapmod.take(factory_id)
    now = clock.now()
    m = FactoryModel(snap, now)
    policies = m.policies
    with db.tx() as c:
        others = holdmod.active_holds(c, factory_id, now.isoformat(timespec="seconds"), exclude_enquiry=enquiry_id)
        held_cap, held_mat = holdmod.aggregate(others)
        states = line_states(m, held_cap)
        ledger = MaterialLedger(m, held_mat)
        result = compute_answer(m, states, ledger, request, others)
        result["previous_promise_check"] = previous_promise_check(c, factory_id, request.get("customer_id"), request["item_id"],
                                                                  request.get("previous_promise_claim"))
        answer_id = next_id(c, "ANS")
        hold_id = None
        if hold and enquiry_id:
            released = holdmod.release_for_enquiry(c, enquiry_id, f"superseded by {answer_id}")
            if result.get("plan"):
                hold_id = next_id(c, "HOLD")
                expires = (now + timedelta(minutes=int(policies.get("provisional_hold_minutes", 120)))).isoformat(timespec="seconds")
                holdmod.insert_hold(c, hold_id, factory_id, enquiry_id, answer_id, request.get("customer_id"), request["item_id"],
                                    float(request["qty"]), result["offer"]["delivery_date"], expires, result["plan"])
                result["hold"] = {"id": hold_id, "status": "PROVISIONAL", "expires_at": expires, "released_previous": released}
        holds_seen = [{"id": h["id"], "enquiry_id": h["enquiry_id"], "expires_at": h["expires_at"],
                       "capacity": h["capacity"], "material": h["material"]} for h in others]
        c.execute("INSERT INTO answers(id, enquiry_id, factory_id, kind, asked_at, asked_by, request, snapshot, holds_seen, result,"
                  " algorithm_version, hold_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (answer_id, enquiry_id, factory_id, kind, now.isoformat(), actor, json.dumps(request),
                   snapmod.pack(snap), json.dumps(holds_seen), json.dumps(result, default=str), ALGORITHM_VERSION, hold_id))
        if enquiry_id:
            c.execute("UPDATE enquiries SET status=?, updated_at=? WHERE id=?", ("ANSWERED", now.isoformat(timespec="seconds"), enquiry_id))
        holdmod.audit(c, factory_id, actor, "ANSWERED", answer_id, {"enquiry_id": enquiry_id, "hold_id": hold_id,
                                                                    "offer": result.get("offer"), "status": result["status"]})
    result["answer_id"] = answer_id
    from engine import wording
    text, source = wording.render(result, request)
    with db.tx() as c:
        c.execute("UPDATE answers SET wording=?, wording_source=? WHERE id=? AND wording IS NULL", (text, source, answer_id))
    result["wording"], result["wording_source"] = text, source
    return result


def recompute_from_record(row) -> dict:
    """Re-run the stored algorithm on the stored snapshot and holds (replay verification)."""
    snap = snapmod.unpack(row["snapshot"])
    m = FactoryModel(snap, clock.parse(row["asked_at"]))
    others = json.loads(row["holds_seen"])
    held_cap, held_mat = holdmod.aggregate(others)
    states = line_states(m, held_cap)
    ledger = MaterialLedger(m, held_mat)
    return compute_answer(m, states, ledger, json.loads(row["request"]), others)
