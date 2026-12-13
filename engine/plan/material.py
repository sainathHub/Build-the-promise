"""Time-phased material availability.

available(item, t) = on_hand - blocked - reserved (firm orders in ERP)
                     - held (open offers in this system) + purchase receipts usable by t.
Incoming supply is never treated as stock on hand: it counts from its usable date.
"""
from __future__ import annotations

from datetime import date, timedelta

from engine.plan.calendar import d
from engine.plan.model import FactoryModel


class MaterialLedger:
    def __init__(self, m: FactoryModel, held: dict[str, float]):
        self.m = m
        self.now_avail: dict[str, float] = {}
        for item_id, s in m.stock.items():
            self.now_avail[item_id] = s.get("on_hand", 0) - s.get("blocked", 0) - s.get("reserved", 0) - held.get(item_id, 0)
        for item_id, q in held.items():
            self.now_avail.setdefault(item_id, -q)
        after = int(m.policies.get("material_usable_after_receipt_days", 1))
        self.receipts: dict[str, list[dict]] = {}
        for po in m.purchase_orders:
            exp = d(po["expected_date"])
            overdue = exp < m.today
            usable = m.cal.add_working_days(max(exp, m.today), after) if after else m.cal.next_working_day(max(exp, m.today))
            self.receipts.setdefault(po["item_id"], []).append(
                {"po_id": po["id"], "qty": float(po["qty"]), "expected_date": po["expected_date"], "usable": usable, "overdue": overdue})
        for lst in self.receipts.values():
            lst.sort(key=lambda r: r["usable"])
        self.taken: dict[str, float] = {}

    def copy(self) -> "MaterialLedger":
        c = object.__new__(MaterialLedger)
        c.m, c.now_avail, c.receipts, c.taken = self.m, dict(self.now_avail), self.receipts, dict(self.taken)
        return c

    def available_now(self, item_id: str) -> float:
        return self.now_avail.get(item_id, 0.0) - self.taken.get(item_id, 0.0)

    def ready(self, item_id: str, qty: float) -> dict:
        """Earliest day `qty` more of this item can be used, and where it comes from."""
        have = self.available_now(item_id)
        if qty <= 1e-9:
            return {"item_id": item_id, "qty": 0, "date": self.m.today, "sources": [], "status": "OK"}
        if have >= qty - 1e-9:
            return {"item_id": item_id, "qty": qty, "date": self.m.today, "status": "IN_STOCK",
                    "sources": [{"type": "stock", "qty": round(qty, 2)}]}
        sources = [{"type": "stock", "qty": round(max(0.0, have), 2)}] if have > 0 else []
        cum = have
        for r in self.receipts.get(item_id, []):
            before = cum
            cum += r["qty"]
            use = max(0.0, min(cum, qty)) - max(0.0, min(before, qty))
            if use > 0:
                sources.append({"type": "purchase_order", "po_id": r["po_id"], "qty": round(use, 2),
                                "expected_date": r["expected_date"], "usable_from": r["usable"].isoformat(),
                                "overdue": r["overdue"]})
            if cum >= qty - 1e-9:
                return {"item_id": item_id, "qty": qty, "date": r["usable"], "status": "AWAITING_SUPPLY", "sources": sources}
        short = qty - max(cum, 0)
        lead = self.m.items.get(item_id, {}).get("purchase_lead_days")
        if lead is None:
            return {"item_id": item_id, "qty": qty, "date": None, "status": "NO_SUPPLY", "shortfall": round(short, 2), "sources": sources}
        day = self.m.cal.next_working_day(self.m.today + timedelta(days=int(lead)))
        sources.append({"type": "new_purchase", "qty": round(short, 2), "assumed_lead_days": lead, "usable_from": day.isoformat()})
        return {"item_id": item_id, "qty": qty, "date": day, "status": "NEEDS_PURCHASE", "shortfall": round(short, 2), "sources": sources}

    def take(self, item_id: str, qty: float) -> None:
        self.taken[item_id] = self.taken.get(item_id, 0.0) + qty
