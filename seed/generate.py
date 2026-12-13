"""Deterministic seed generator for two factories.

factory_a: 3 lines, Mon-Sat two shifts, ~40 products, 200 open orders, 12 months of history.
factory_b: 2 lines, Sun-Thu one shift, different products and two-step routes.

Imperfections on purpose: stock partly reserved, sub-components shared across products,
planned maintenance on Line 3, products sold in sets, Line 2 late far more often than Line 1,
some partial completions, a price list that changes on 1 January.

    python -m seed.generate        # writes seed/factory_a/bundle.json and seed/factory_b/bundle.json
"""
from __future__ import annotations

import json
import math
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from engine.plan.calendar import FactoryCalendar

OUT = Path(__file__).resolve().parent
ANCHOR = datetime.fromisoformat("2026-12-14T16:40:00+05:30")  # the brief's 4:40 pm


def iso(x: date) -> str:
    return x.isoformat()


class Placer:
    """Fills lines day by day to a target utilisation and returns per-day segments."""

    def __init__(self, cal: FactoryCalendar):
        self.cal = cal
        self.used: dict[tuple[str, date], float] = {}

    def place(self, line: str, start: date, minutes: float, util) -> list[dict]:
        segs, day = [], start
        guard = 0
        while minutes > 0.01 and guard < 400:
            guard += 1
            cap = self.cal.capacity(line, day) * util(line, day)
            free = cap - self.used.get((line, day), 0)
            if free > 1:
                take = min(free, minutes)
                self.used[(line, day)] = self.used.get((line, day), 0) + take
                segs.append({"day": iso(day), "minutes": round(take, 1)})
                minutes -= take
            day += timedelta(days=1)
        return segs

    def first_free(self, line: str, start: date, util) -> date:
        day = start
        for _ in range(400):
            if self.cal.capacity(line, day) * util(line, day) - self.used.get((line, day), 0) > 30:
                return day
            day += timedelta(days=1)
        return day


def late_days(rng: random.Random, profile: list[tuple[int, float]]) -> int:
    r, acc = rng.random(), 0.0
    for d, p in profile:
        acc += p
        if r <= acc:
            return d
    return profile[-1][0]


# ---------------------------------------------------------------------------
def factory_a() -> dict:
    rng = random.Random(20261214)
    fid = "FAC-A"
    factory = {"id": fid, "name": "Coupling Works (Factory A)", "timezone": "Asia/Kolkata", "currency": "INR",
               "email_domain": "factory-a.example", "dispatch_calendar_id": "CAL-A",
               "policies": {"provisional_hold_minutes": 120, "offer_hold_hours": 48, "dispatch_lead_working_days": 1,
                            "at_risk_probability_threshold": 0.5, "likelihood_prior_strength": 20,
                            "horizon_days": 120, "material_usable_after_receipt_days": 1,
                            "pre_approved_rules": ["AUTO_NOTIFY_UNDER_REVIEW"]}}
    holidays = ["2025-12-25", "2026-01-01", "2026-01-26", "2026-03-04", "2026-08-15", "2026-10-02", "2026-11-09",
                "2026-12-25", "2027-01-01", "2027-01-26"]
    calendars = [{"id": "CAL-A", "name": "Mon-Sat, two shifts",
                  "shifts": [{"weekdays": [0, 1, 2, 3, 4, 5], "start": "06:00", "end": "14:00"},
                             {"weekdays": [0, 1, 2, 3, 4, 5], "start": "14:00", "end": "22:00"}],
                  "holidays": holidays}]
    lines = [{"id": "L1", "name": "Line 1 (Machining)", "calendar_id": "CAL-A", "cost_per_hour": 1200, "status": "ACTIVE"},
             {"id": "L2", "name": "Line 2 (Assembly)", "calendar_id": "CAL-A", "cost_per_hour": 1500, "status": "ACTIVE"},
             {"id": "L3", "name": "Line 3 (Press & Finish)", "calendar_id": "CAL-A", "cost_per_hour": 1000, "status": "ACTIVE"}]
    maintenance = [{"id": "MT-001", "line_id": "L3", "start": "2026-12-17T06:00:00+05:30", "end": "2026-12-17T22:00:00+05:30",
                    "reason": "Planned press maintenance"},
                   {"id": "MT-002", "line_id": "L1", "start": "2027-01-09T06:00:00+05:30", "end": "2027-01-09T14:00:00+05:30",
                    "reason": "Spindle service"}]
    overtime_options = []
    sun = date(2026, 12, 20)
    for i in range(8):
        for ln, cost in (("L1", 1800), ("L2", 2250)):
            day = sun + timedelta(days=7 * i)
            overtime_options.append({"id": f"OT-{ln}-{iso(day)}", "line_id": ln, "day": iso(day), "minutes": 480,
                                     "cost_per_hour": cost, "note": "Sunday morning overtime shift"})
    cal = FactoryCalendar(factory, calendars, lines, maintenance)

    # ---- items and BOM ---------------------------------------------------
    items, bom, routings = [], [], []

    def item(id_, name, kind, mob, uom="pcs", aliases=(), sales_uom=None, lead=None, family=None):
        items.append({"id": id_, "name": name, "kind": kind, "make_or_buy": mob, "base_uom": uom,
                      "aliases": list(aliases), "sales_uom": sales_uom or {"uom": uom, "pieces_per_uom": 1},
                      "purchase_lead_days": lead, "family": family})

    def route(item_id, ops):
        routings.append({"item_id": item_id, "operations": [
            {"seq": i + 1, "name": name, "eligible": [{"line_id": l, "setup_min": s, "minutes_per_unit": m} for l, s, m in elig]}
            for i, (name, elig) in enumerate(ops)]})

    item("RM-STEEL-BAR", "Steel bar EN8", "RAW", "BUY", "kg", lead=7)
    item("RM-STEEL-PLATE", "Steel plate 12mm", "RAW", "BUY", "kg", lead=10)
    for s in ("S", "M", "L"):
        item(f"RM-CASTING-{s}", f"Grey iron casting {s}", "RAW", "BUY", lead=21)
        item(f"RM-BOX-{s}", f"Carton box {s}", "RAW", "BUY", lead=5)
    item("RM-BOLT-M8", "Bolt M8 x 40", "RAW", "BUY", lead=4)
    item("RM-BOLT-M12", "Bolt M12 x 60", "RAW", "BUY", lead=4)
    item("RM-KEY", "Parallel key", "RAW", "BUY", lead=6)
    item("RM-SHEET", "Steel sheet 2mm", "RAW", "BUY", "kg", lead=8)

    sizes = [28, 38, 48, 60, 75, 90]
    sz = lambda n: "S" if n <= 38 else ("M" if n <= 60 else "L")
    for n in sizes:
        item(f"SUB-HUB-{n}", f"Coupling hub {n}mm", "SUB", "MAKE", family="hub")
        bom.append({"parent_id": f"SUB-HUB-{n}", "children": [{"child_id": "RM-STEEL-BAR", "qty_per": round(0.02 * n, 2)}]})
        route(f"SUB-HUB-{n}", [("MACHINING", [("L1", 60, round(1.0 + n / 60, 2))])])
    for s in ("S", "M", "L"):
        item(f"SUB-SPIDER-{s}", f"Elastomer spider {s}", "SUB", "BUY", lead=14, family="spider")
    for n in [48, 60, 75, 90, 110, 125]:
        item(f"SUB-FLANGE-{n}", f"Flange half {n}mm", "SUB", "MAKE", family="flange")
        bom.append({"parent_id": f"SUB-FLANGE-{n}", "children": [{"child_id": "RM-STEEL-PLATE", "qty_per": round(0.03 * n, 2)}]})
        route(f"SUB-FLANGE-{n}", [("PRESSING", [("L3", 45, round(0.8 + n / 100, 2))])])

    finished = []

    def fg(id_, name, children, ops, aliases=(), sales_uom=None, family=None, price=0):
        item(id_, name, "FINISHED", "MAKE", aliases=aliases, sales_uom=sales_uom, family=family)
        bom.append({"parent_id": id_, "children": [{"child_id": c, "qty_per": q} for c, q in children]})
        route(id_, ops)
        finished.append((id_, price))

    for n in sizes:
        fg(f"FG-JAW-{n}", f"Jaw Coupling {n}mm", [(f"SUB-HUB-{n}", 2), (f"SUB-SPIDER-{sz(n)}", 1), (f"RM-BOX-{sz(n)}", 1)],
           [("ASSEMBLY", [("L2", 45, round(1.2 + n / 50, 2)), ("L1", 60, round(2.4 + n / 40, 2))])],
           aliases=[f"{n}mm coupling", f"{n} mm coupling", f"coupling {n}mm", f"jaw coupling {n}"], family="jaw", price=180 + 9 * n)
        fg(f"FG-FLEX-{n}", f"Flex Coupling {n}mm", [(f"SUB-HUB-{n}", 2), (f"SUB-SPIDER-{sz(n)}", 1), ("RM-BOLT-M8", 4), (f"RM-BOX-{sz(n)}", 1)],
           [("ASSEMBLY", [("L2", 45, round(1.5 + n / 45, 2))])], aliases=[f"flex coupling {n}", f"flexible coupling {n}mm"],
           family="flex", price=220 + 10 * n)
        fg(f"FG-SLV-{n}", f"Sleeve Coupling {n}mm", [(f"RM-CASTING-{sz(n)}", 1), ("RM-KEY", 2), (f"RM-BOX-{sz(n)}", 1)],
           [("FINISHING", [("L3", 40, round(1.0 + n / 60, 2))])], aliases=[f"sleeve coupling {n}"], family="sleeve", price=150 + 6 * n)
    for n in [48, 60, 75, 90, 110, 125]:
        fg(f"FG-FLG-{n}", f"Flange Coupling {n}mm", [(f"SUB-FLANGE-{n}", 2), ("RM-BOLT-M12", 6), ("RM-KEY", 2), (f"RM-BOX-{sz(min(n, 90))}", 1)],
           [("ASSEMBLY", [("L3", 50, round(1.4 + n / 50, 2)), ("L2", 50, round(1.6 + n / 45, 2))])],
           aliases=[f"flange coupling {n}"], family="flange", price=320 + 12 * n)
    for n in [60, 75, 90, 110]:
        fg(f"FG-GEAR-{n}", f"Gear Coupling {n}mm", [(f"RM-CASTING-{sz(min(n, 90))}", 2), ("RM-KEY", 2), ("RM-BOLT-M12", 8), (f"RM-BOX-{sz(min(n, 90))}", 1)],
           [("MACHINING", [("L1", 60, round(2.0 + n / 30, 2))]), ("ASSEMBLY", [("L2", 45, round(1.5 + n / 60, 2))])],
           aliases=[f"gear coupling {n}"], family="gear", price=650 + 15 * n)
    for s, label in (("S", "small"), ("M", "medium"), ("L", "large")):
        fg(f"FG-SPSET-{s}", f"Spider Replacement Set {s} (set of 4)", [(f"SUB-SPIDER-{s}", 1)],
           [("PACKING", [("L2", 20, 0.4)])], aliases=[f"spider set {s.lower()}", f"{label} spider set", f"replacement spider {label}"],
           sales_uom={"uom": "set", "pieces_per_uom": 4}, family="spares", price=60)
    fg("FG-BOLTKIT-M12", "Coupling Bolt Kit M12 (set of 10)", [("RM-BOLT-M12", 1)], [("PACKING", [("L3", 15, 0.15)])],
       aliases=["bolt kit m12", "m12 bolt kit"], sales_uom={"uom": "set", "pieces_per_uom": 10}, family="spares", price=35)
    for s in ("S", "M", "L"):
        fg(f"FG-GUARD-{s}", f"Coupling Guard {s}", [("RM-SHEET", {"S": 1.2, "M": 1.8, "L": 2.6}[s]), ("RM-BOLT-M8", 4)],
           [("PRESSING", [("L3", 30, {"S": 1.1, "M": 1.4, "L": 1.8}[s])])], aliases=[f"coupling guard {s.lower()}"],
           family="guard", price={"S": 400, "M": 520, "L": 690}[s])
    for n in [48, 60, 75, 90]:
        fg(f"FG-JAWSS-{n}", f"Jaw Coupling {n}mm Stainless", [(f"SUB-HUB-{n}", 2), (f"SUB-SPIDER-{sz(n)}", 1), (f"RM-BOX-{sz(n)}", 1)],
           [("ASSEMBLY", [("L2", 60, round(1.6 + n / 45, 2))])], aliases=[f"stainless jaw coupling {n}", f"ss coupling {n}mm"],
           family="jaw_ss", price=520 + 14 * n)
    assert 38 <= len(finished) <= 42, len(finished)

    bom_of = {b["parent_id"]: b["children"] for b in bom}
    route_of = {r["item_id"]: r for r in routings}

    # ---- customers ----------------------------------------------------------
    names = ["Nilgiri Agro Machines", "Shakti Heavy Industries", "Kaveri Pumps", "Deccan Conveyors", "Sahyadri Mills",
             "Godavari Fans", "Aravalli Cement Plant", "Konkan Marine Drives", "Narmada Textiles", "Vindhya Mining Equipment",
             "Tapti Compressors", "Malabar Food Machinery", "Thar Solar Trackers", "Chambal Gearboxes", "Satpura Steel Rolling",
             "Brahmaputra Blowers", "Mahanadi Paper Works", "Krishna Water Systems", "Pennar Packaging", "Cauvery Mixers",
             "Sabari Lifts", "Periyar Rubber Works", "Kosi Agro Tools", "Luni Ceramics", "Sharavati Hydro Services",
             "Tungabhadra Crushers", "Bhima Motors", "Hooghly Jute Machines", "Yamuna HVAC", "Sutlej Tractors Parts"]
    customers = []
    for i, nm in enumerate(names):
        slug = nm.lower().split()[0]
        customers.append({"id": f"C{i + 1:03d}", "name": nm, "email_domains": [f"{slug}.example"],
                          "tier": "A" if nm.startswith("Shakti") else ("B" if i < 10 else "C"),
                          "contact": f"buyer@{slug}.example"})
    weights = [3 if c["tier"] == "A" else 1 for c in customers]
    weights[1] = 12  # Shakti is the largest customer

    # ---- open work and orders ---------------------------------------------
    placer = Placer(cal)
    today = ANCHOR.date()

    def util(line: str, day: date) -> float:
        if day < today:
            return 0.0
        if line == "L2":
            if day <= date(2026, 12, 19):
                return 0.70
            if day <= date(2026, 12, 26):
                return 0.375 if day == date(2026, 12, 23) else 1.0  # 600 free minutes on Wed 23 Dec
            return 0.82
        if line == "L1":
            return 0.62
        return 0.74

    def pick_fg_for(line: str) -> str:
        cands = [fid_ for fid_, _ in finished if route_of[fid_]["operations"][0]["eligible"][0]["line_id"] == line]
        return rng.choice(cands)

    work_orders, sales_orders = [], []
    stock_need: dict[str, float] = {}
    wo_n, so_n = 0, 0
    cursors = {"L1": today, "L2": today, "L3": today}
    so_target = 200
    line_cycle = ["L2", "L2", "L3", "L1", "L2", "L3"]
    k = 0
    while so_n < so_target:
        line = line_cycle[k % len(line_cycle)]
        k += 1
        fg_id = pick_fg_for(line)
        ops = route_of[fg_id]["operations"]
        last = ops[0]["eligible"][0]
        qty_minutes = rng.choice([180, 240, 300, 360, 420, 480, 600])
        step = 40 if next(i for i in items if i["id"] == fg_id)["sales_uom"]["pieces_per_uom"] != 1 else 10
        qty = max(step, int(qty_minutes / last["minutes_per_unit"] / step) * step)
        start = placer.first_free(line, cursors[line], util)
        wos_for_order = []
        prev_end = None
        for op in ops:
            el = op["eligible"][0]
            st = start if prev_end is None else max(start, prev_end + timedelta(days=1))
            segs = placer.place(el["line_id"], placer.first_free(el["line_id"], st, util),
                                el["setup_min"] + qty * el["minutes_per_unit"], util)
            wo_n += 1
            wos_for_order.append({"id": f"WO-{wo_n:05d}", "item_id": fg_id, "qty": qty, "line_id": el["line_id"],
                                  "operation_seq": op["seq"], "segments": segs, "status": "PLANNED",
                                  "planned_start": segs[0]["day"], "planned_end": segs[-1]["day"]})
            prev_end = date.fromisoformat(segs[-1]["day"])
        cursors[line] = start
        so_n += 1
        sid = f"SO-{so_n:05d}"
        cust = rng.choices(customers, weights)[0]
        finish = prev_end
        buffer = rng.choice([0, 1, 1, 2, 2, 3, 4])
        committed = cal.add_working_days(finish, 1 + buffer)
        reserve = []
        for ch in bom_of[fg_id]:
            q = ch["qty_per"] * qty
            reserve.append({"item_id": ch["child_id"], "qty": round(q, 2)})
            stock_need[ch["child_id"]] = stock_need.get(ch["child_id"], 0) + q
        for w in wos_for_order:
            w["sales_order_id"] = sid
            if date.fromisoformat(w["planned_start"]) <= today:
                w["status"] = "IN_PROGRESS"
        work_orders += wos_for_order
        su = next(i for i in items if i["id"] == fg_id)["sales_uom"]
        sales_orders.append({"id": sid, "customer_id": cust["id"], "item_id": fg_id,
                             "qty": qty / su["pieces_per_uom"] if su["pieces_per_uom"] != 1 else qty,
                             "unit": su["uom"] if su["pieces_per_uom"] != 1 else "pcs", "committed_date": iso(committed), "status": "OPEN",
                             "customer_po": f"PO-{cust['id']}-{rng.randint(1000, 9999)}",
                             "created_at": iso(today - timedelta(days=rng.randint(3, 40))), "reserved": reserve, "source": "seed"})

    # stock replenishment work for made sub-components (load on L1/L3 without a customer order)
    for _ in range(18):
        sub = rng.choice([i["id"] for i in items if i["kind"] == "SUB" and i["make_or_buy"] == "MAKE"])
        el = route_of[sub]["operations"][0]["eligible"][0]
        qty = rng.choice([100, 150, 200, 300])
        start = today + timedelta(days=rng.randint(0, 30))
        segs = placer.place(el["line_id"], placer.first_free(el["line_id"], start, util), el["setup_min"] + qty * el["minutes_per_unit"], util)
        wo_n += 1
        work_orders.append({"id": f"WO-{wo_n:05d}", "item_id": sub, "qty": qty, "line_id": el["line_id"], "operation_seq": 1,
                            "segments": segs, "status": "PLANNED", "planned_start": segs[0]["day"], "planned_end": segs[-1]["day"],
                            "sales_order_id": None})
    for w in work_orders:
        w["sequence"] = f"{w['planned_start']}~{w['id']}"
        w["original_planned_end"] = w["planned_end"]

    # ---- stock: reserved for open orders, plus a free margin (some tight) ----
    free_margin = {"SUB-HUB-60": 350, "SUB-SPIDER-M": 180, "SUB-SPIDER-S": 120, "RM-CASTING-L": 40, "SUB-FLANGE-90": 30}
    stock = []
    for it in items:
        if it["kind"] == "FINISHED":
            continue
        need = round(stock_need.get(it["id"], 0), 1)
        margin = free_margin.get(it["id"], rng.choice([200, 400, 800, 1500]) if it["base_uom"] == "pcs" else rng.choice([300, 800, 2000]))
        blocked = rng.choice([0, 0, 0, 10, 25]) if it["base_uom"] == "pcs" else 0
        stock.append({"item_id": it["id"], "on_hand": round(need + margin + blocked, 1), "reserved": need, "blocked": blocked})
    purchase_orders = [
        {"id": "PUR-0001", "item_id": "SUB-SPIDER-M", "qty": 300, "expected_date": "2026-12-15", "status": "CONFIRMED", "supplier": "Supplier 1"},
        {"id": "PUR-0002", "item_id": "RM-CASTING-L", "qty": 200, "expected_date": "2026-12-28", "status": "CONFIRMED", "supplier": "Supplier 2"},
        {"id": "PUR-0003", "item_id": "SUB-SPIDER-S", "qty": 400, "expected_date": "2027-01-05", "status": "CONFIRMED", "supplier": "Supplier 1"},
        {"id": "PUR-0004", "item_id": "RM-STEEL-BAR", "qty": 2000, "expected_date": "2026-12-21", "status": "CONFIRMED", "supplier": "Supplier 3"},
    ]
    prices = []
    for fid_, p in finished:
        prices.append({"id": f"PR-{fid_}-26H2", "item_id": fid_, "unit_price": p, "currency": "INR",
                       "valid_from": "2026-07-01", "valid_to": "2026-12-31"})
        prices.append({"id": f"PR-{fid_}-27H1", "item_id": fid_, "unit_price": round(p * 1.04, 2), "currency": "INR",
                       "valid_from": "2027-01-01", "valid_to": "2027-06-30"})

    # ---- 12 months of planned vs actual ------------------------------------
    profiles = {"L1": [(-1, 0.06), (0, 0.80), (1, 0.08), (2, 0.04), (3, 0.02)],
                "L2": [(-1, 0.04), (0, 0.56), (1, 0.18), (2, 0.12), (3, 0.06), (4, 0.03), (6, 0.01)],
                "L3": [(-1, 0.05), (0, 0.70), (1, 0.13), (2, 0.07), (3, 0.04), (5, 0.01)]}
    history = []
    day = today - timedelta(days=365)
    hn = 0
    fg_by_line = {ln: [fid_ for fid_, _ in finished if any(e["line_id"] == ln for op in route_of[fid_]["operations"] for e in op["eligible"])]
                  for ln in ("L1", "L2", "L3")}
    while day < today - timedelta(days=1):
        for ln in ("L1", "L2", "L3"):
            if not cal.is_working_day("CAL-A", day):
                continue
            for _ in range(2):
                hn += 1
                late = late_days(rng, profiles[ln])
                if ln == "L2" and day.month in (10, 11):  # festival season is worse on Line 2
                    late += rng.choice([0, 0, 1])
                actual = cal.add_working_days(day, late) if late else day
                qty = rng.choice([50, 100, 150, 200, 250, 300])
                done = qty if rng.random() > 0.05 else int(qty * rng.uniform(0.7, 0.95))
                history.append({"work_order_id": f"HWO-{hn:05d}", "item_id": rng.choice(fg_by_line[ln]), "line_id": ln,
                                "planned_completion": iso(day), "actual_completion": iso(actual),
                                "planned_qty": qty, "completed_qty": done})
        day += timedelta(days=1)

    return {"factory": factory,
            "erp": {"customers": customers, "items": items, "bom": bom, "stock": stock, "purchase_orders": purchase_orders,
                    "prices": prices, "sales_orders": sales_orders},
            "production": {"factory": factory, "lines": lines, "calendars": calendars, "maintenance": maintenance,
                           "downtime": [], "overtime_options": overtime_options, "overtime_applied": [],
                           "routings": routings, "work_orders": work_orders, "history": history},
            "mailbox": {"messages": []}}


# ---------------------------------------------------------------------------
def factory_b() -> dict:
    """A different factory: valves, Sun-Thu one shift, two lines, two-step routes."""
    rng = random.Random(777)
    fid = "FAC-B"
    factory = {"id": fid, "name": "Valve Works (Factory B)", "timezone": "Asia/Dubai", "currency": "AED",
               "email_domain": "factory-b.example", "dispatch_calendar_id": "CAL-B",
               "policies": {"provisional_hold_minutes": 60, "offer_hold_hours": 24, "dispatch_lead_working_days": 2,
                            "at_risk_probability_threshold": 0.6, "likelihood_prior_strength": 10,
                            "horizon_days": 120, "material_usable_after_receipt_days": 0,
                            "pre_approved_rules": ["AUTO_NOTIFY_UNDER_REVIEW"]}}
    calendars = [{"id": "CAL-B", "name": "Sun-Thu, one shift",
                  "shifts": [{"weekdays": [6, 0, 1, 2, 3], "start": "07:00", "end": "16:00"}],
                  "holidays": ["2026-12-02", "2026-12-03", "2027-01-01"]}]
    lines = [{"id": "VA", "name": "Valve Assembly", "calendar_id": "CAL-B", "cost_per_hour": 90, "status": "ACTIVE"},
             {"id": "VT", "name": "Pressure Test Bench", "calendar_id": "CAL-B", "cost_per_hour": 120, "status": "ACTIVE"}]
    cal = FactoryCalendar(factory, calendars, lines)
    items, bom, routings, finished = [], [], [], []
    for it in [("RB-BODY-S", "Valve body small"), ("RB-BODY-L", "Valve body large"), ("RB-BALL", "Stainless ball"),
               ("RB-SEAL", "PTFE seal kit"), ("RB-HANDLE", "Lever handle"), ("RB-STEM", "Valve stem")]:
        items.append({"id": it[0], "name": it[1], "kind": "RAW", "make_or_buy": "BUY", "base_uom": "pcs", "aliases": [],
                      "sales_uom": {"uom": "pcs", "pieces_per_uom": 1}, "purchase_lead_days": 10, "family": None})
    for n, body in [(15, "S"), (20, "S"), (25, "S"), (40, "L"), (50, "L")]:
        for kind, extra in (("Ball", "RB-BALL"), ("Gate", "RB-STEM")):
            iid = f"VB-{kind.upper()}-{n}"
            items.append({"id": iid, "name": f"{kind} Valve DN{n}", "kind": "FINISHED", "make_or_buy": "MAKE", "base_uom": "pcs",
                          "aliases": [f"dn{n} {kind.lower()} valve", f"{kind.lower()} valve {n}"],
                          "sales_uom": {"uom": "pcs", "pieces_per_uom": 1}, "purchase_lead_days": None, "family": kind.lower()})
            bom.append({"parent_id": iid, "children": [{"child_id": f"RB-BODY-{body}", "qty_per": 1}, {"child_id": extra, "qty_per": 1},
                                                       {"child_id": "RB-SEAL", "qty_per": 1}, {"child_id": "RB-HANDLE", "qty_per": 1}]})
            routings.append({"item_id": iid, "operations": [
                {"seq": 1, "name": "ASSEMBLY", "eligible": [{"line_id": "VA", "setup_min": 30, "minutes_per_unit": round(3 + n / 10, 1)}]},
                {"seq": 2, "name": "PRESSURE_TEST", "eligible": [{"line_id": "VT", "setup_min": 15, "minutes_per_unit": 2.0}]}]})
            finished.append(iid)
    customers = [{"id": f"B{i:02d}", "name": nm, "email_domains": [f"{nm.split()[0].lower()}.example"], "tier": "B",
                  "contact": f"procurement@{nm.split()[0].lower()}.example"}
                 for i, nm in enumerate(["Dune Utilities", "Oasis Desalination", "Falcon Refinery Services", "Pearl District Cooling"], 1)]
    placer = Placer(cal)
    today = ANCHOR.astimezone(cal.tz).date()
    util = lambda line, day: 0.0 if day < today else 0.7
    work_orders, sales_orders, need = [], [], {}
    for i in range(30):
        fg_ = rng.choice(finished)
        qty = rng.choice([20, 40, 60, 80])
        r = next(r for r in routings if r["item_id"] == fg_)
        start, prev = today + timedelta(days=rng.randint(0, 20)), None
        sid = f"SO-{i + 1:05d}"
        for op in r["operations"]:
            el = op["eligible"][0]
            st = start if prev is None else max(start, prev + timedelta(days=1))
            segs = placer.place(el["line_id"], placer.first_free(el["line_id"], st, util), el["setup_min"] + qty * el["minutes_per_unit"], util)
            work_orders.append({"id": f"WO-{len(work_orders) + 1:05d}", "item_id": fg_, "qty": qty, "line_id": el["line_id"],
                                "operation_seq": op["seq"], "segments": segs, "status": "PLANNED", "planned_start": segs[0]["day"],
                                "planned_end": segs[-1]["day"], "original_planned_end": segs[-1]["day"],
                                "sequence": f"{segs[0]['day']}~WO-{len(work_orders) + 1:05d}", "sales_order_id": sid})
            prev = date.fromisoformat(segs[-1]["day"])
        reserve = [{"item_id": c["child_id"], "qty": c["qty_per"] * qty} for c in next(b for b in bom if b["parent_id"] == fg_)["children"]]
        for rr in reserve:
            need[rr["item_id"]] = need.get(rr["item_id"], 0) + rr["qty"]
        sales_orders.append({"id": sid, "customer_id": rng.choice(customers)["id"], "item_id": fg_, "qty": qty, "unit": "pcs",
                             "committed_date": iso(cal.add_working_days(prev, 2 + rng.choice([0, 1, 2]))), "status": "OPEN",
                             "customer_po": f"B-PO-{i}", "created_at": iso(today), "reserved": reserve, "source": "seed"})
    stock = [{"item_id": it["id"], "on_hand": need.get(it["id"], 0) + rng.choice([50, 120, 300]),
              "reserved": need.get(it["id"], 0), "blocked": 0} for it in items if it["kind"] == "RAW"]
    prices = [{"id": f"PR-{f}", "item_id": f, "unit_price": 140 + 3 * int(f.split("-")[-1]), "currency": "AED",
               "valid_from": "2026-10-01", "valid_to": "2027-03-31"} for f in finished]
    history = []
    day = today - timedelta(days=180)
    while day < today - timedelta(days=1):
        if cal.is_working_day("CAL-B", day):
            for ln, prof in (("VA", [(0, 0.82), (1, 0.12), (2, 0.06)]), ("VT", [(0, 0.9), (1, 0.1)])):
                late = late_days(rng, prof)
                history.append({"work_order_id": f"HB-{len(history) + 1:05d}", "item_id": rng.choice(finished), "line_id": ln,
                                "planned_completion": iso(day), "actual_completion": iso(cal.add_working_days(day, late) if late else day),
                                "planned_qty": 40, "completed_qty": 40})
        day += timedelta(days=1)
    return {"factory": factory,
            "erp": {"customers": customers, "items": items, "bom": bom, "stock": stock, "purchase_orders": [],
                    "prices": prices, "sales_orders": sales_orders},
            "production": {"factory": factory, "lines": lines, "calendars": calendars, "maintenance": [], "downtime": [],
                           "overtime_options": [], "overtime_applied": [], "routings": routings,
                           "work_orders": work_orders, "history": history},
            "mailbox": {"messages": []}}


def main() -> None:
    for name, fn in (("factory_a", factory_a), ("factory_b", factory_b)):
        b = fn()
        (OUT / name).mkdir(exist_ok=True)
        (OUT / name / "bundle.json").write_text(json.dumps(b, indent=1))
        e, p = b["erp"], b["production"]
        print(f"{name}: {len(e['items'])} items ({sum(1 for i in e['items'] if i['kind'] == 'FINISHED')} products), "
              f"{len(e['sales_orders'])} open orders, {len(p['work_orders'])} work orders, {len(p['history'])} history rows")


if __name__ == "__main__":
    main()
