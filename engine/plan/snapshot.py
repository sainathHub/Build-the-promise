"""A snapshot is every fact a calculation used, fetched through the adapters.
It is stored with each answer so the answer can be replayed exactly."""
from __future__ import annotations

import json
import zlib
from datetime import timedelta

from common import clock
from engine.adapters import clients
from engine.likelihood import model as lk
from engine.plan.calendar import FactoryCalendar


def take(factory_id: str) -> dict:
    cl = clients(factory_id)
    p, e = cl.production, cl.erp
    factory = p.factory()
    snap = {
        "factory_id": factory_id,
        "taken_at": clock.now_iso(),
        "factory": factory,
        "lines": p.list("lines"),
        "calendars": p.list("calendars"),
        "maintenance": p.list("maintenance"),
        "downtime": p.list("downtime"),
        "overtime_options": p.list("overtime-options"),
        "overtime_applied": p.list("overtime-applied"),
        "routings": p.list("routings"),
        "work_orders": p.open_work_orders(),
        "items": e.items(),
        "bom": e.bom(),
        "stock": e.stock(),
        "purchase_orders": e.purchase_orders(),
        "prices": e.prices(),
        "sales_orders": e.open_orders(),
        "cursors": {"production": p.events(10**12)["last_seq"], "erp": e.events(10**12)["last_seq"]},
    }
    cal = FactoryCalendar(factory, snap["calendars"], snap["lines"])
    history = p.history()
    k = factory.get("policies", {}).get("likelihood_prior_strength", 20)
    snap["likelihood"] = lk.fit(history, cal, k, cache_key=factory_id)
    return snap


def pack(snap: dict) -> bytes:
    return zlib.compress(json.dumps(snap, separators=(",", ":")).encode(), 6)


def unpack(blob: bytes) -> dict:
    return json.loads(zlib.decompress(blob))
