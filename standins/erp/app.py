"""ERP stand-in: customers, items, two-level BOM, stock, purchase orders,
prices with validity dates, quotations and sales orders."""
from fastapi import Body, Header, HTTPException
from pydantic import BaseModel

from common import clock
from common.standin import make_app

app, store = make_app("erp", "ERP stand-in")

KINDS = ["customers", "items", "bom", "stock", "purchase_orders", "prices", "sales_orders", "quotations"]
ID_FIELD = {"customers": "id", "items": "id", "bom": "parent_id", "stock": "item_id",
            "purchase_orders": "id", "prices": "id", "sales_orders": "id", "quotations": "id"}


@app.post("/factories/{factory_id}/import")
def import_bundle(factory_id: str, bundle: dict = Body(...)):
    """Replace this factory's ERP data with the bundle's `erp` section (see docs/api.md)."""
    with store.tx() as c:
        c.execute("DELETE FROM docs WHERE factory_id=?", (factory_id,))
        counts = {}
        for kind in KINDS:
            rows = bundle.get(kind, [])
            for r in rows:
                store.put(c, factory_id, kind, str(r[ID_FIELD[kind]]), r)
            counts[kind] = len(rows)
        store.emit(c, factory_id, "FACTORY_IMPORTED", counts, source="import")
    return {"factory_id": factory_id, "imported": counts}


# ---- reads -----------------------------------------------------------------
@app.get("/factories/{factory_id}/customers")
def customers(factory_id: str):
    return store.all(factory_id, "customers")


@app.get("/factories/{factory_id}/customers/resolve")
def resolve_customer(factory_id: str, email: str):
    domain = email.split("@")[-1].lower().strip(">")
    for cu in store.all(factory_id, "customers"):
        if domain in [d.lower() for d in cu.get("email_domains", [])]:
            return cu
    raise HTTPException(404, f"no customer for domain {domain}")


@app.get("/factories/{factory_id}/items")
def items(factory_id: str, kind: str | None = None):
    rows = store.all(factory_id, "items")
    return [r for r in rows if not kind or r.get("kind") == kind]


@app.get("/factories/{factory_id}/items/{item_id}")
def item(factory_id: str, item_id: str):
    r = store.get(factory_id, "items", item_id)
    if not r:
        raise HTTPException(404, "item not found")
    return r


@app.get("/factories/{factory_id}/bom")
def bom_all(factory_id: str):
    return store.all(factory_id, "bom")


@app.get("/factories/{factory_id}/items/{item_id}/bom")
def bom(factory_id: str, item_id: str):
    return store.get(factory_id, "bom", item_id) or {"parent_id": item_id, "children": []}


@app.get("/factories/{factory_id}/stock")
def stock(factory_id: str):
    return store.all(factory_id, "stock")


@app.get("/factories/{factory_id}/purchase-orders")
def purchase_orders(factory_id: str):
    return [p for p in store.all(factory_id, "purchase_orders") if p.get("status") != "RECEIVED"]


@app.get("/factories/{factory_id}/prices")
def prices(factory_id: str, item_id: str | None = None, on: str | None = None):
    rows = store.all(factory_id, "prices")
    if item_id:
        rows = [p for p in rows if p["item_id"] == item_id]
    if on:
        rows = [p for p in rows if p["valid_from"] <= on <= p["valid_to"]]
    return rows


@app.get("/factories/{factory_id}/sales-orders")
def sales_orders(factory_id: str, status: str | None = None, customer_id: str | None = None):
    rows = store.all(factory_id, "sales_orders")
    if status == "open":
        rows = [r for r in rows if r["status"] in ("OPEN", "IN_PRODUCTION")]
    elif status:
        rows = [r for r in rows if r["status"] == status]
    if customer_id:
        rows = [r for r in rows if r["customer_id"] == customer_id]
    return rows


@app.get("/factories/{factory_id}/quotations")
def quotations(factory_id: str):
    return store.all(factory_id, "quotations")


# ---- writes ----------------------------------------------------------------
class QuotationIn(BaseModel):
    enquiry_ref: str
    customer_id: str
    item_id: str
    qty: float
    unit: str
    unit_price: float
    currency: str
    delivery_date: str
    valid_until: str
    source: str = "external"


@app.post("/factories/{factory_id}/quotations")
def create_quotation(factory_id: str, q: QuotationIn, idempotency_key: str = Header(...)):
    """One quotation per idempotency key. Re-posting the same key revises it instead of creating another."""
    with store.tx() as c:
        qid = f"QT-{idempotency_key}"
        existing = store.get(factory_id, "quotations", qid, c)
        data = q.model_dump() | {"id": qid, "revision": (existing or {}).get("revision", 0) + 1,
                                 "created_at": (existing or {}).get("created_at", clock.now_iso())}
        if existing and {k: existing.get(k) for k in q.model_dump()} == q.model_dump():
            return existing
        store.put(c, factory_id, "quotations", qid, data)
        store.emit(c, factory_id, "QUOTATION_SAVED", {"id": qid, "revision": data["revision"]}, source=q.source)
    return data


class Reserve(BaseModel):
    item_id: str
    qty: float


class SalesOrderIn(BaseModel):
    customer_id: str
    item_id: str
    qty: float
    unit: str = "pcs"
    committed_date: str
    customer_po: str | None = None
    reserve: list[Reserve] = []
    source: str = "external"


@app.post("/factories/{factory_id}/sales-orders")
def create_sales_order(factory_id: str, so: SalesOrderIn, idempotency_key: str = Header(...)):
    """Creates a firm order and reserves its materials. Same key twice returns the same order."""
    with store.tx() as c:
        prior = store.idem_get(c, f"so:{factory_id}:{idempotency_key}")
        if prior:
            return prior
        n = c.execute("SELECT COUNT(*) FROM docs WHERE factory_id=? AND kind='sales_orders'", (factory_id,)).fetchone()[0]
        sid = f"SO-{n + 1:05d}"
        while store.get(factory_id, "sales_orders", sid, c):
            n += 1
            sid = f"SO-{n + 1:05d}"
        data = so.model_dump() | {"id": sid, "status": "OPEN", "created_at": clock.now_iso(),
                                  "reserved": [r.model_dump() for r in so.reserve]}
        data.pop("reserve")
        for r in so.reserve:
            st = store.get(factory_id, "stock", r.item_id, c) or {"item_id": r.item_id, "on_hand": 0, "reserved": 0, "blocked": 0}
            st["reserved"] = st.get("reserved", 0) + r.qty
            store.put(c, factory_id, "stock", r.item_id, st)
        store.put(c, factory_id, "sales_orders", sid, data)
        store.emit(c, factory_id, "SALES_ORDER_CREATED", {"id": sid, "customer_id": so.customer_id, "item_id": so.item_id,
                                                          "qty": so.qty, "committed_date": so.committed_date}, source=so.source)
        store.idem_put(c, f"so:{factory_id}:{idempotency_key}", data)
    return data


@app.patch("/factories/{factory_id}/sales-orders/{order_id}")
def update_sales_order(factory_id: str, order_id: str, patch: dict = Body(...)):
    """Change committed_date or status. `source` names who changed it."""
    source = patch.pop("source", "external")
    with store.tx() as c:
        so = store.get(factory_id, "sales_orders", order_id, c)
        if not so:
            raise HTTPException(404, "order not found")
        allowed = {k: v for k, v in patch.items() if k in ("committed_date", "status")}
        so.update(allowed)
        store.put(c, factory_id, "sales_orders", order_id, so)
        store.emit(c, factory_id, "SALES_ORDER_UPDATED", {"id": order_id, **allowed}, source=source)
    return so


@app.patch("/factories/{factory_id}/purchase-orders/{po_id}")
def update_purchase_order(factory_id: str, po_id: str, patch: dict = Body(...)):
    """A supplier changes a delivery: expected_date, qty or status. `occurred_at` is when the supplier said so."""
    source, occurred = patch.pop("source", "external"), patch.pop("occurred_at", None)
    with store.tx() as c:
        po = store.get(factory_id, "purchase_orders", po_id, c)
        if not po:
            raise HTTPException(404, "purchase order not found")
        allowed = {k: v for k, v in patch.items() if k in ("expected_date", "qty", "status")}
        before = {k: po.get(k) for k in allowed}
        po.update(allowed)
        store.put(c, factory_id, "purchase_orders", po_id, po)
        store.emit(c, factory_id, "PURCHASE_ORDER_UPDATED", {"id": po_id, "item_id": po.get("item_id"), "before": before, **allowed},
                   occurred_at=occurred, source=source)
    return po


class StockMove(BaseModel):
    item_id: str
    qty_delta: float
    kind: str = "CONSUME"  # CONSUME | RECEIVE | BLOCK | UNBLOCK
    reason: str = ""
    occurred_at: str | None = None
    source: str = "external"


@app.post("/factories/{factory_id}/stock-movements")
def stock_move(factory_id: str, m: StockMove, idempotency_key: str | None = Header(None)):
    with store.tx() as c:
        if store.idem_get(c, idempotency_key and f"mv:{factory_id}:{idempotency_key}"):
            return store.get(factory_id, "stock", m.item_id, c)
        st = store.get(factory_id, "stock", m.item_id, c) or {"item_id": m.item_id, "on_hand": 0, "reserved": 0, "blocked": 0}
        if m.kind in ("CONSUME", "RECEIVE"):
            st["on_hand"] = st.get("on_hand", 0) + m.qty_delta
        elif m.kind == "BLOCK":
            st["blocked"] = st.get("blocked", 0) + abs(m.qty_delta)
        elif m.kind == "UNBLOCK":
            st["blocked"] = max(0, st.get("blocked", 0) - abs(m.qty_delta))
        store.put(c, factory_id, "stock", m.item_id, st)
        store.emit(c, factory_id, "STOCK_MOVED", m.model_dump(exclude={"source", "occurred_at"}),
                   occurred_at=m.occurred_at, source=m.source)
        store.idem_put(c, idempotency_key and f"mv:{factory_id}:{idempotency_key}", st)
    return st
