"""Earliest-feasible planning of one request against free capacity and material.

Declared objective (the "best plan" of Rule 9): never move existing commitments;
among eligible lines pick the earliest finish, then the lowest cost. Jobs may be
split across days. Operations hand off on the next working day. Made sub-components
are taken from stock first; only the shortfall is manufactured.
This is a greedy heuristic, not a proven optimum.
"""
from __future__ import annotations

import copy
from datetime import date, timedelta

from engine.plan.material import MaterialLedger
from engine.plan.model import FactoryModel


class Infeasible(Exception):
    pass


def _fill(m: FactoryModel, free: dict[date, float], start: date, minutes: float) -> tuple[list[dict], date | None]:
    claims, left = [], minutes
    for day in m.days(start):
        f = free.get(day, 0.0)
        if f > 1e-6 and left > 1e-6:
            take = min(f, left)
            claims.append({"day": day.isoformat(), "minutes": round(take, 1)})
            left -= take
        if left <= 1e-6:
            return claims, day
    return claims, None


def schedule_ops(m: FactoryModel, states: dict, item_id: str, qty: float, start: date) -> list[dict]:
    ops_out = []
    cur = start
    for op in m.routing.get(item_id, []):
        options = []
        for el in op["eligible"]:
            ln = el["line_id"]
            if ln not in states:
                continue
            minutes = el["setup_min"] + qty * el["minutes_per_unit"]
            claims, finish = _fill(m, states[ln]["free"], cur, minutes)
            cost = minutes / 60 * float(m.lines[ln].get("cost_per_hour", 0))
            options.append({"line_id": ln, "minutes": round(minutes, 1), "claims": claims, "finish": finish, "cost": round(cost, 2)})
        feasible = [o for o in options if o["finish"]]
        if not feasible:
            raise Infeasible(f"no capacity within the planning horizon for {op['name']} of {item_id}")
        best = min(feasible, key=lambda o: (o["finish"], o["cost"]))
        for c in best["claims"]:
            states[best["line_id"]]["free"][date.fromisoformat(c["day"])] -= c["minutes"]
        ops_out.append({"item_id": item_id, "seq": op["seq"], "name": op["name"], "line_id": best["line_id"],
                        "minutes": best["minutes"], "cost": best["cost"], "claims": best["claims"],
                        "start": best["claims"][0]["day"], "finish": best["finish"].isoformat(), "earliest_allowed": cur.isoformat(),
                        "alternatives": [{"line_id": o["line_id"], "finish": o["finish"].isoformat() if o["finish"] else None,
                                          "cost": o["cost"]} for o in options if o is not best]})
        cur = m.cal.next_working_day(best["finish"], m.cal.line_cal(best["line_id"]), inclusive=False)
    return ops_out


def plan(m: FactoryModel, states: dict, ledger: MaterialLedger, item_id: str, qty: float) -> dict:
    """Plan `qty` base units of a finished item. Mutates states/ledger (pass copies)."""
    if item_id not in m.routing:
        raise Infeasible(f"no routing for {item_id}")
    material, pre_ops, gates = [], [], []
    for ch in m.bom.get(item_id, []):
        cid, req = ch["child_id"], ch["qty_per"] * qty
        citem = m.items.get(cid, {})
        if citem.get("make_or_buy") == "MAKE" and cid in m.routing:
            use = min(max(0.0, ledger.available_now(cid)), req)
            make = req - use
            if use > 0:
                ledger.take(cid, use)
                material.append({"item_id": cid, "qty": round(use, 2), "date": m.today.isoformat(), "status": "IN_STOCK",
                                 "sources": [{"type": "stock", "qty": round(use, 2)}]})
            if make > 1e-6:
                g_ready = m.today
                for g in m.bom.get(cid, []):
                    r = ledger.ready(g["child_id"], g["qty_per"] * make)
                    if r["date"] is None:
                        raise Infeasible(f"no supply for {g['child_id']}")
                    ledger.take(g["child_id"], g["qty_per"] * make)
                    material.append(r | {"date": r["date"].isoformat(), "for": cid})
                    g_ready = max(g_ready, r["date"])
                ops = schedule_ops(m, states, cid, make, g_ready)
                for o in ops:
                    o["qty"] = round(make, 2)
                pre_ops += ops
                done = date.fromisoformat(ops[-1]["finish"])
                gates.append((m.cal.next_working_day(done, inclusive=False), f"making {round(make)} x {m.item_name(cid)} on {m.line_name(ops[-1]['line_id'])}", ops[-1]["line_id"]))
        else:
            r = ledger.ready(cid, req)
            if r["date"] is None:
                raise Infeasible(f"no supply for {cid}: short {r.get('shortfall')}")
            ledger.take(cid, req)
            material.append(r | {"date": r["date"].isoformat()})
            if r["date"] > m.today:
                gates.append((r["date"], f"{m.item_name(cid)} available from {r['date'].isoformat()}", None))
    start = max([m.today] + [g[0] for g in gates])
    fg_ops = schedule_ops(m, states, item_id, qty, start)
    for o in fg_ops:
        o["qty"] = round(qty, 2)
    finish = date.fromisoformat(fg_ops[-1]["finish"])
    first_start = date.fromisoformat(fg_ops[0]["start"])
    binding = None
    if gates and start > m.today:
        g = max(gates, key=lambda g: g[0])
        binding = {"type": "material" if g[2] is None else "sub_component", "detail": g[1], "until": g[0].isoformat(), "line_id": g[2]}
    if first_start > start or binding is None:
        binding = {"type": "capacity", "detail": f"first free capacity on {m.line_name(fg_ops[0]['line_id'])}",
                   "until": first_start.isoformat(), "line_id": fg_ops[0]["line_id"]} if first_start > start else (binding or {
                       "type": "none", "detail": "materials in stock and capacity free", "until": start.isoformat(), "line_id": None})
    chain = ([pre_ops[-1]["line_id"]] if binding and binding["type"] == "sub_component" and pre_ops else []) + [o["line_id"] for o in fg_ops]
    return {"item_id": item_id, "qty": qty, "material": material, "operations": pre_ops + fg_ops,
            "production_start": start.isoformat(), "production_finish": finish.isoformat(),
            "delivery_date": m.delivery_from_finish(finish).isoformat(), "binding": binding, "risk_chain_lines": chain}


def try_plan(m, states, ledger, item_id, qty):
    s, l = copy_states(states), ledger.copy()
    try:
        return plan(m, s, l, item_id, qty), s, l
    except Infeasible as e:
        return {"infeasible": str(e)}, None, None


def copy_states(states: dict) -> dict:
    return {ln: {"free": dict(v["free"])} for ln, v in states.items()}
