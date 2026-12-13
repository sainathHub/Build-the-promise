"""Registering a factory: the only step needed to run a new factory. No code change."""
from __future__ import annotations

import json

from common import clock
from engine.adapters import clients
from engine.config import DEFAULT_URLS
from engine.db import db, next_id
from engine.notify import token_for
from engine.promise.holds import audit


def register(factory_id: str, urls: dict | None = None) -> dict:
    urls = {k: v for k, v in (urls or {}).items() if v}
    now = clock.now_iso()
    with db.tx() as c:
        c.execute("INSERT INTO factories(id, urls, registered_at) VALUES (?,?,?) ON CONFLICT(id) DO UPDATE SET urls=excluded.urls",
                  (factory_id, json.dumps(urls), now))
    cl = clients(factory_id)
    factory = cl.production.factory()
    cursors = {"production": cl.production.events(10**12)["last_seq"], "erp": cl.erp.events(10**12)["last_seq"], "mailbox": 0}
    orders = cl.erp.open_orders()
    customers = cl.erp.customers()
    names = {cu["id"]: cu["name"] for cu in customers}
    items = {i["id"]: i for i in cl.erp.items()}
    created = 0
    with db.tx() as c:
        for src, seq in cursors.items():
            c.execute("INSERT INTO cursors VALUES (?,?,?) ON CONFLICT(factory_id, source) DO UPDATE SET last_seq=excluded.last_seq",
                      (factory_id, src, seq))
        for so in orders:
            created += import_order(c, factory_id, so, "ERP_IMPORT")
        audit(c, factory_id, "system", "FACTORY_REGISTERED", factory_id, {"urls": urls, "orders": len(orders)})
    for cu in customers:
        cl.feed.register_customer(cu["id"], cu["name"], token_for(factory_id, cu["id"]))
    for so in orders:
        it = items.get(so["item_id"], {})
        cl.feed.put_order({"customer_id": so["customer_id"], "order_ref": so["id"], "product": it.get("name", so["item_id"]),
                           "qty": so["qty"], "unit": so.get("unit", "pcs"), "committed_date": so["committed_date"],
                           "status": "CONFIRMED", "message": "", "as_of": now})
    cl.feed.heartbeat()
    return {"factory_id": factory_id, "name": factory.get("name"), "commitments_imported": created, "customers": len(customers),
            "urls": DEFAULT_URLS | urls}


def import_order(c, factory_id: str, so: dict, source: str, hold_id: str | None = None) -> int:
    if c.execute("SELECT 1 FROM commitments WHERE factory_id=? AND sales_order_id=?", (factory_id, so["id"])).fetchone():
        return 0
    cid = next_id(c, "COM")
    now = clock.now_iso()
    c.execute("INSERT INTO commitments(id, factory_id, customer_id, sales_order_id, item_id, qty, unit, committed_date, status, source,"
              " hold_id, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (cid, factory_id, so["customer_id"], so["id"], so["item_id"], so["qty"], so.get("unit", "pcs"), so["committed_date"],
               "ACTIVE", source, hold_id, now, now))
    c.execute("INSERT INTO commitment_versions VALUES (?,?,?,?,?,?)", (cid, 1, so["committed_date"], f"recorded from {source}", None, now))
    return 1
