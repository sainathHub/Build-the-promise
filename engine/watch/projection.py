"""Where every open order will actually finish, given today's facts.

Capacity: each line's queue re-flowed (see capacity.reflow_line).
Material: stock and incoming supply allocated to open orders, started work first,
then by committed date; an order whose material arrives after its planned start
slips by that many working days.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from engine.likelihood import model as lk
from engine.plan.calendar import d
from engine.plan.capacity import reflow_line, wos_on
from engine.plan.model import FactoryModel


def material_ready(m: FactoryModel) -> dict[str, dict]:
    after = int(m.policies.get("material_usable_after_receipt_days", 1))
    receipts = defaultdict(list)
    for po in m.purchase_orders:
        exp = max(d(po["expected_date"]), m.today)
        receipts[po["item_id"]].append((m.cal.add_working_days(exp, after) if after else exp, float(po["qty"])))
    for v in receipts.values():
        v.sort()
    started = {w["sales_order_id"] for w in m.work_orders if w.get("sales_order_id") and (w["status"] == "IN_PROGRESS" or d(w["planned_start"]) <= m.today)}
    orders = sorted(m.sales_orders.values(), key=lambda s: (0 if s["id"] in started else 1, s["committed_date"], s["id"]))
    cum: dict[str, float] = defaultdict(float)
    out = {}
    for so in orders:
        worst, short = m.today, []
        for r in so.get("reserved", []):
            it = r["item_id"]
            cum[it] += float(r["qty"])
            st = m.stock.get(it, {})
            supply = st.get("on_hand", 0) - st.get("blocked", 0)
            if supply >= cum[it] - 1e-6:
                continue
            ready = None
            for day, q in receipts.get(it, []):
                supply += q
                if supply >= cum[it] - 1e-6:
                    ready = day
                    break
            short.append({"item_id": it, "ready": ready.isoformat() if ready else None})
            worst = None if ready is None or worst is None else max(worst, ready)
        out[so["id"]] = {"ready": worst, "short": short, "started": so["id"] in started}
    return out


def project(m: FactoryModel, wos: list[dict] | None = None, extra_capacity: dict | None = None,
            modes: dict | None = None) -> dict:
    """modes: {line_id: {"priority": [...], "from_day": date, "earliest": {...}}} to re-place work by priority."""
    wos = wos if wos is not None else m.work_orders
    finish, placements = {}, {}
    for line_id in m.lines:
        cap = None
        if extra_capacity and line_id in extra_capacity:
            cap = {day: m.cal.capacity(line_id, day) + extra_capacity[line_id].get(day, 0) for day in m.days()}
        kw = (modes or {}).get(line_id, {})
        rf = reflow_line(m, line_id, wos_on(m, line_id, wos), capacity_override=cap, **kw)
        finish.update(rf["finish"])
        placements.update(rf["placements"])
    mat = material_ready(m)
    by_so = defaultdict(list)
    for w in wos:
        if w.get("sales_order_id"):
            by_so[w["sales_order_id"]].append(w)
    out = {}
    for so_id, ws in by_so.items():
        so = m.sales_orders.get(so_id)
        if not so:
            continue
        fg = sorted([w for w in ws if w["item_id"] == so["item_id"]] or ws, key=lambda w: w.get("operation_seq", 1))
        prev_delta, fin, lines = 0, None, []
        for w in fg:
            f = finish.get(w["id"])
            orig = d(w["planned_end"]) if w.get("planned_end") else None
            if f is None:
                fin = None
                break
            if prev_delta > 0 and orig:
                f = max(f, m.cal.add_working_days(orig, prev_delta, m.cal.line_cal(w["line_id"])))
            prev_delta = m.cal.working_days_between(orig, f, m.cal.line_cal(w["line_id"])) if orig else 0
            fin = f
            lines.append(w["line_id"])
        mr = mat.get(so_id, {})
        mat_delay = 0
        if fin and mr and not mr.get("started"):
            start = min(d(w["planned_start"]) for w in fg)
            if mr["ready"] is None:
                fin = None
            elif mr["ready"] > start:
                mat_delay = m.cal.working_days_between(start, mr["ready"])
                fin = m.cal.add_working_days(fin, mat_delay)
        delivery = m.delivery_from_finish(fin) if fin else None
        committed = d(so["committed_date"])
        slack = m.cal.working_days_between(delivery, committed) if delivery else -99
        out[so_id] = {"finish": fin.isoformat() if fin else None, "delivery": delivery.isoformat() if delivery else None,
                      "committed": so["committed_date"], "late_by_working_days": max(0, -slack) if delivery else None,
                      "at_risk": delivery is None or delivery > committed, "lines": lines,
                      "p_on_time": lk.prob_within(m.likelihood, lines or [], slack) if delivery else 0.0,
                      "material_delay_working_days": mat_delay, "material_short": mr.get("short", []),
                      "wo_ids": [w["id"] for w in ws]}
    return {"orders": out, "placements": placements, "finish": finish}


def segments_from(placements: list) -> list[dict]:
    agg = defaultdict(float)
    for day, mins in placements:
        agg[day] += mins
    return [{"day": k.isoformat(), "minutes": round(v, 1)} for k, v in sorted(agg.items())]
