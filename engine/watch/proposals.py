"""Ways to respond to a change, each compared with doing nothing.

Only options the data supports are proposed: overtime windows that exist in the
production data, alternative lines that the routing allows, and re-sequencing.
Every proposal states the outcome it protects, its cost, who else moves, and the
risk of doing nothing. Nothing here changes anything; a person decides.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

from engine.plan.calendar import d
from engine.plan.capacity import line_states
from engine.plan.model import FactoryModel
from engine.watch.projection import project, segments_from


def _summary(m: FactoryModel, proj: dict, base: dict, committed_ids: dict, at_risk_ids: list[str]) -> dict:
    rows, protects, still_late, others = [], [], [], []
    for so_id, p in proj["orders"].items():
        if so_id not in committed_ids:
            continue
        b = base["orders"].get(so_id, {})
        moved = p["delivery"] != b.get("delivery")
        if so_id in at_risk_ids:
            (protects if not p["at_risk"] else still_late).append(so_id)
        elif moved:
            delta = m.cal.working_days_between(d(b["delivery"]), d(p["delivery"])) if b.get("delivery") and p["delivery"] else None
            others.append({"sales_order_id": so_id, "commitment_id": committed_ids[so_id], "from": b.get("delivery"),
                           "to": p["delivery"], "delta_working_days": delta, "becomes_late": p["at_risk"] and not b.get("at_risk")})
        if so_id in at_risk_ids or moved:
            rows.append({"sales_order_id": so_id, "commitment_id": committed_ids[so_id], "committed": p["committed"],
                         "projected_delivery": p["delivery"], "late_by_working_days": p["late_by_working_days"],
                         "p_on_time": p["p_on_time"]})
    return {"protects": protects, "still_late": still_late, "others_moved": others, "commitments": rows}


def _changed_wos(m: FactoryModel, proj: dict, wos: list[dict]) -> dict:
    out = {}
    for w in wos:
        pl = proj["placements"].get(w["id"])
        if pl is None:
            continue
        new = segments_from(pl)
        old = [s for s in w["segments"] if d(s["day"]) >= m.today]
        if [(s["day"], round(s["minutes"])) for s in new] != [(s["day"], round(float(s["minutes"]))) for s in old]:
            past = [s for s in w["segments"] if d(s["day"]) < m.today]
            out[w["id"]] = {"line_id": w["line_id"], "segments": past + new}
    return out


def build(m: FactoryModel, committed_ids: dict, at_risk_ids: list[str], held_cap: dict) -> dict:
    base = project(m)
    risk_lines = sorted({ln for so in at_risk_ids for ln in base["orders"][so]["lines"]} or set())
    dn = _summary(m, base, base, committed_ids, at_risk_ids)
    late = [r for r in dn["commitments"] if r["sales_order_id"] in at_risk_ids]
    risk_text = {
        "commitments_late": len(late),
        "total_working_days_late": sum((r["late_by_working_days"] or 0) for r in late),
        "expected_missed_commitments": round(sum(1 - r["p_on_time"] for r in late), 2),
        "customers_affected": len({committed_ids[r["sales_order_id"]] for r in late}),
    }
    proposals = [{"id": "P0", "kind": "DO_NOTHING", "title": "Keep the current sequence and let the queue slip",
                  "action": "No production change. Revised dates are accepted for the late commitments.",
                  "cost": {"amount": 0, "currency": m.factory.get("currency", ""), "detail": "No extra production cost; late deliveries."},
                  **dn, "changes": {"work_orders": _changed_wos(m, base, m.work_orders), "overtime": []}}]

    # 1) overtime that exists in the data, on the lines carrying at-risk work
    opts = sorted([o for o in m.snap.get("overtime_options", []) if o["line_id"] in risk_lines and m.today <= d(o["day"]) <= m.horizon_end],
                  key=lambda o: o["day"])
    applied_ids = {a.get("id", "").replace("OTA-", "") for a in m.snap.get("overtime_applied", [])}
    chosen, extra, best = [], {}, None
    for o in opts:
        if o["id"] in applied_ids:
            continue
        chosen.append(o)
        extra.setdefault(o["line_id"], {})
        extra[o["line_id"]][d(o["day"])] = extra[o["line_id"]].get(d(o["day"]), 0) + float(o["minutes"])
        proj = project(m, extra_capacity=extra)
        s = _summary(m, proj, base, committed_ids, at_risk_ids)
        if best is None or len(s["protects"]) > len(best[1]["protects"]):
            best = (list(chosen), s, proj)
        if not s["still_late"]:
            break
    if best and best[1]["protects"]:
        ch, s, proj = best
        cost = sum(o["minutes"] / 60 * o["cost_per_hour"] for o in ch)
        proposals.append({"id": "P1", "kind": "OVERTIME", "title": "Add overtime shift(s) on " + ", ".join(sorted({m.line_name(o['line_id']) for o in ch})),
                          "action": "Run " + "; ".join(f"{o['minutes']:g} min on {m.line_name(o['line_id'])} {o['day']}" for o in ch) + ".",
                          "cost": {"amount": round(cost), "currency": m.factory.get("currency", ""), "detail": f"{len(ch)} overtime window(s) at the data's overtime rates."},
                          **s, "changes": {"work_orders": _changed_wos(m, proj, m.work_orders), "overtime": ch}})

    # 2) move at-risk work to another line the routing allows, using only free capacity
    wos = copy.deepcopy(m.work_orders)
    by_id = {w["id"]: w for w in wos}
    states = line_states(m, held_cap, wos)
    moved, cost = [], 0.0
    order = sorted(at_risk_ids, key=lambda so: committed_ids.get(so, "") and base["orders"][so]["committed"])
    for so_id in order:
        for wid in base["orders"][so_id]["wo_ids"]:
            w = by_id[wid]
            ops = m.routing.get(w["item_id"], [])
            op = next((o for o in ops if o["seq"] == w.get("operation_seq", 1)), None)
            if not op:
                continue
            cur = next((e for e in op["eligible"] if e["line_id"] == w["line_id"]), None)
            future = sum(float(s["minutes"]) for s in w["segments"] if d(s["day"]) >= m.today)
            if not cur or future <= 0:
                continue
            frac = max(0.0, min(1.0, (future - cur["setup_min"]) / max(1e-6, w["qty"] * cur["minutes_per_unit"])))
            rem_qty = w["qty"] * frac
            for alt in op["eligible"]:
                if alt["line_id"] == w["line_id"]:
                    continue
                need = alt["setup_min"] + rem_qty * alt["minutes_per_unit"]
                free = states[alt["line_id"]]["free"]
                segs, left = [], need
                for day in m.days(m.today):
                    take = min(free.get(day, 0), left)
                    if take > 1:
                        segs.append({"day": day.isoformat(), "minutes": round(take, 1)})
                        left -= take
                    if left <= 1:
                        break
                if left > 1:
                    continue
                trial = copy.deepcopy(wos)
                tw = next(x for x in trial if x["id"] == wid)
                tw["line_id"] = alt["line_id"]
                tw["segments"] = [s for s in w["segments"] if d(s["day"]) < m.today] + segs
                tw["sequence"] = segs[0]["day"] + "~" + wid
                tp = project(m, wos=trial)
                if tp["orders"][so_id]["delivery"] and (not base["orders"][so_id]["delivery"] or tp["orders"][so_id]["delivery"] < base["orders"][so_id]["delivery"]):
                    wos = trial
                    by_id = {x["id"]: x for x in wos}
                    for s in segs:
                        free[d(s["day"])] -= s["minutes"]
                    extra_cost = need / 60 * m.lines[alt["line_id"]].get("cost_per_hour", 0) - future / 60 * m.lines[w["line_id"]].get("cost_per_hour", 0)
                    cost += max(0.0, extra_cost)
                    moved.append(f"{wid} ({m.item_name(w['item_id'])}, {rem_qty:.0f} pcs) from {m.line_name(w['line_id'])} to {m.line_name(alt['line_id'])}")
                    break
    if moved:
        proj = project(m, wos=wos)
        s = _summary(m, proj, base, committed_ids, at_risk_ids)
        if s["protects"] or any(r["projected_delivery"] for r in s["commitments"]):
            changes = _changed_wos(m, proj, wos)
            for w in wos:
                if w["line_id"] != next(x for x in m.work_orders if x["id"] == w["id"])["line_id"]:
                    changes.setdefault(w["id"], {"segments": w["segments"]})["line_id"] = w["line_id"]
            proposals.append({"id": "P2", "kind": "ALTERNATIVE_LINE", "title": "Move work to another line that can make it",
                              "action": "Move " + "; ".join(moved) + ". Uses only capacity nobody else holds.",
                              "cost": {"amount": round(cost), "currency": m.factory.get("currency", ""),
                                       "detail": "Extra run and setup time on the slower line, at its hourly rate."},
                              **s, "changes": {"work_orders": changes, "overtime": []}})

    # 3) re-sequence the affected lines by committed date (earliest due first)
    due = {w["id"]: (m.sales_orders.get(w.get("sales_order_id") or "", {}).get("committed_date") or "9999") for w in m.work_orders}
    modes = {}
    for ln in risk_lines:
        ws = [w for w in m.work_orders if w["line_id"] == ln]
        earliest = {w["id"]: max(m.today, d(min(s["day"] for s in w["segments"]))) for w in ws if w["segments"]}
        modes[ln] = {"priority": sorted([w["id"] for w in ws], key=lambda x: (due[x], x)), "from_day": m.today, "earliest": earliest}
    if modes:
        proj = project(m, modes=modes)
        s = _summary(m, proj, base, committed_ids, at_risk_ids)
        if s["protects"]:
            proposals.append({"id": "P3", "kind": "RESEQUENCE", "title": "Re-sequence the affected line(s) by committed date",
                              "action": "Run work on " + ", ".join(m.line_name(l) for l in modes) + " in order of committed delivery date; nothing starts before its planned start.",
                              "cost": {"amount": 0, "currency": m.factory.get("currency", ""),
                                       "detail": "No extra production cost; the cost is borne by the orders that move later (listed)."},
                              **s, "changes": {"work_orders": _changed_wos(m, proj, m.work_orders), "overtime": []}})
    for p in proposals:
        p["risk_of_doing_nothing"] = risk_text
        p["outcome_protected"] = (f"Keeps {len(p['protects'])} of {len(at_risk_ids)} at-risk commitment(s) on their committed date"
                                  if p["kind"] != "DO_NOTHING" else "Protects production cost and every other order's slot; at-risk commitments slip.")
    return {"proposals": proposals, "base": base}


def expedite(m: FactoryModel, so_id: str, committed_ids: dict) -> dict:
    """What-if: run one order's work first on its lines from today. Changes nothing.
    Compared against the same re-placement with today's sequence, so only the jump shows."""
    target = [w for w in m.work_orders if w.get("sales_order_id") == so_id]
    if not target:
        raise KeyError(f"no open work for {so_id}")
    base_modes = {}
    for ln in {w["line_id"] for w in target}:
        ws = [w for w in m.work_orders if w["line_id"] == ln]
        seq = sorted(ws, key=lambda w: (w.get("sequence") or "", w["id"]))
        base_modes[ln] = {"priority": [w["id"] for w in seq], "from_day": m.today,
                          "earliest": {w["id"]: max(m.today, d(min(s["day"] for s in w["segments"]))) for w in ws if w["segments"]}}
    base = project(m, modes=base_modes)
    modes = {}
    for ln in {w["line_id"] for w in target}:
        ws = [w for w in m.work_orders if w["line_id"] == ln]
        seq = sorted(ws, key=lambda w: (w.get("sequence") or "", w["id"]))
        tids = [w["id"] for w in target if w["line_id"] == ln]
        earliest = {w["id"]: max(m.today, d(min(s["day"] for s in w["segments"]))) for w in ws if w["segments"]}
        for t in tids:
            earliest[t] = m.today
        modes[ln] = {"priority": tids + [w["id"] for w in seq if w["id"] not in tids], "from_day": m.today, "earliest": earliest}
    proj = project(m, modes=modes)
    moves = []
    for sid, p in proj["orders"].items():
        b = base["orders"].get(sid)
        if b and p["delivery"] != b["delivery"]:
            moves.append({"sales_order_id": sid, "commitment_id": committed_ids.get(sid), "customer_id": m.sales_orders[sid]["customer_id"],
                          "committed": p["committed"], "from": b["delivery"], "to": p["delivery"],
                          "delta_working_days": m.cal.working_days_between(d(b["delivery"]), d(p["delivery"])) if b["delivery"] and p["delivery"] else None,
                          "becomes_late": p["at_risk"] and not b["at_risk"], "late_after": p["at_risk"], "p_on_time_after": p["p_on_time"]})
    moves.sort(key=lambda x: (x["sales_order_id"] != so_id, x["delta_working_days"] or 0))
    return {"target": so_id, "moves": moves,
            "summary": {"orders_moved_later": sum(1 for x in moves if (x["delta_working_days"] or 0) > 0),
                        "orders_becoming_late": sum(1 for x in moves if x["becomes_late"]),
                        "target_from": base["orders"][so_id]["delivery"], "target_to": proj["orders"][so_id]["delivery"]}}
