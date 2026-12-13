"""Turns a snapshot into lookup tables the planner uses. Pure: no I/O."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from engine.plan.calendar import FactoryCalendar, d


class FactoryModel:
    def __init__(self, snap: dict, now: datetime):
        self.snap = snap
        self.now = now
        f = snap["factory"]
        self.factory = f
        self.policies = f.get("policies", {})
        self.cal = FactoryCalendar(f, snap["calendars"], snap["lines"], snap["maintenance"], snap["downtime"],
                                   snap.get("overtime_applied", []))
        self.today = self.cal.local_now(now).date()
        self.horizon_end = self.today + timedelta(days=int(self.policies.get("horizon_days", 120)))
        self.items = {i["id"]: i for i in snap["items"]}
        self.bom = {b["parent_id"]: b["children"] for b in snap["bom"]}
        self.routing = {r["item_id"]: r["operations"] for r in snap["routings"]}
        self.stock = {s["item_id"]: s for s in snap["stock"]}
        self.purchase_orders = snap["purchase_orders"]
        self.lines = {l["id"]: l for l in snap["lines"]}
        self.work_orders = snap["work_orders"]
        self.sales_orders = {s["id"]: s for s in snap["sales_orders"]}
        self.likelihood = snap["likelihood"]
        self.dispatch_days = int(self.policies.get("dispatch_lead_working_days", 1))

    def days(self, start: date | None = None, end: date | None = None):
        cur, end = start or self.today, end or self.horizon_end
        while cur <= end:
            yield cur
            cur += timedelta(days=1)

    def delivery_from_finish(self, finish: date) -> date:
        return self.cal.add_working_days(finish, self.dispatch_days)

    def price_on(self, item_id: str, day: date) -> dict | None:
        for p in self.snap.get("prices", []):
            if p["item_id"] == item_id and p["valid_from"] <= day.isoformat() <= p["valid_to"]:
                return p
        return None

    def line_name(self, line_id: str) -> str:
        return self.lines.get(line_id, {}).get("name", line_id)

    def item_name(self, item_id: str) -> str:
        return self.items.get(item_id, {}).get("name", item_id)
