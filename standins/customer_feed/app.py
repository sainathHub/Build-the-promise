"""Customer feed stand-in: what each customer may see about their own orders.

Only the engine writes (with a service token). Customers read their own orders
with their own token. The schema is a whitelist: anything else is rejected, so an
internal field cannot leak by accident. The customer view is served from here, so
it can only ever show what this service holds.
"""
import html
import os

from fastapi import Body, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict

from common import clock
from common.standin import make_app

app, store = make_app("customer_feed", "Customer feed stand-in")
SERVICE_TOKEN = os.environ.get("FEED_SERVICE_TOKEN", "engine-service-token")
STATUSES = {"OFFERED", "CONFIRMED", "UNDER_REVIEW", "DATE_CHANGED", "IN_PRODUCTION", "DISPATCHED", "DELIVERED"}


def _service(token: str | None):
    if token != SERVICE_TOKEN:
        raise HTTPException(403, "engine service token required")


class CustomerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    display_name: str
    token: str


class OrderView(BaseModel):
    """Every field a customer may see. Nothing else is accepted."""
    model_config = ConfigDict(extra="forbid")
    customer_id: str
    order_ref: str
    product: str
    qty: float
    unit: str
    committed_date: str | None
    status: str
    message: str = ""
    as_of: str


@app.put("/factories/{factory_id}/customers/{customer_id}")
def register_customer(factory_id: str, customer_id: str, c_in: CustomerIn, x_service_token: str | None = Header(None)):
    _service(x_service_token)
    with store.tx() as c:
        store.put(c, "_global", "tokens", c_in.token, {"factory_id": factory_id, "customer_id": customer_id,
                                                        "display_name": c_in.display_name})
    return {"ok": True}


@app.put("/factories/{factory_id}/orders/{order_ref}")
def put_order(factory_id: str, order_ref: str, view: OrderView, x_service_token: str | None = Header(None)):
    _service(x_service_token)
    if view.status not in STATUSES:
        raise HTTPException(422, f"status must be one of {sorted(STATUSES)}")
    with store.tx() as c:
        store.put(c, factory_id, f"orders:{view.customer_id}", order_ref, view.model_dump())
        store.emit(c, factory_id, "FEED_UPDATED", {"order_ref": order_ref, "customer_id": view.customer_id,
                                                   "status": view.status}, source="engine")
    return view


@app.post("/factories/{factory_id}/heartbeat")
def heartbeat(factory_id: str, x_service_token: str | None = Header(None)):
    """The engine says 'I re-checked every commitment at this time'."""
    _service(x_service_token)
    with store.tx() as c:
        store.put(c, factory_id, "meta", "heartbeat", {"checked_at": clock.now_iso()})
    return {"ok": True}


def _who(token: str | None) -> dict:
    who = store.get("_global", "tokens", token or "")
    if not who:
        raise HTTPException(401, "unknown customer token")
    return who


def _orders(who: dict) -> list[dict]:
    rows = store.all(who["factory_id"], f"orders:{who['customer_id']}")
    hb = store.get(who["factory_id"], "meta", "heartbeat") or {}
    now = clock.now()
    for r in rows:
        r["information_age_minutes"] = round((now - clock.parse(r["as_of"])).total_seconds() / 60)
        r["last_checked_at"] = hb.get("checked_at")
    return sorted(rows, key=lambda r: r["order_ref"])


@app.get("/me/orders")
def my_orders(x_customer_token: str | None = Header(None), token: str | None = Query(None)):
    return _orders(_who(x_customer_token or token))


@app.get("/me/orders/{order_ref}")
def my_order(order_ref: str, x_customer_token: str | None = Header(None), token: str | None = Query(None)):
    for o in _orders(_who(x_customer_token or token)):
        if o["order_ref"] == order_ref:
            return o
    raise HTTPException(404, "order not found")


@app.get("/ui", response_class=HTMLResponse)
def customer_ui(token: str | None = Query(None)):
    if not token:
        return HTMLResponse("<h2>Customer view</h2><form><label>Your access token <input name=token></label> <button>Open</button></form>")
    who = _who(token)
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(o['order_ref'])}</td><td>{e(o['product'])}</td><td>{o['qty']:g} {e(o['unit'])}</td>"
        f"<td><b>{e(o['committed_date'] or '-')}</b></td><td>{e(o['status'])}</td><td>{e(o['message'])}</td>"
        f"<td>{e(o['as_of'][:16].replace('T', ' '))}<br><small>{o['information_age_minutes']} min ago</small></td></tr>"
        for o in _orders(who))
    return HTMLResponse(f"""<!doctype html><html><head><title>My orders</title><meta http-equiv=refresh content=30>
<style>body{{font-family:system-ui;margin:2rem}}table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:.4rem .6rem;text-align:left}}</style></head>
<body><h2>Orders for {e(who['display_name'])}</h2>
<p>Information as of the time shown on each row. Last full check: {e(str(_orders(who)[0]['last_checked_at'] if rows else '-'))}</p>
<table><tr><th>Order</th><th>Product</th><th>Qty</th><th>Committed date</th><th>Status</th><th>Note</th><th>Information as of</th></tr>{rows}</table>
</body></html>""")
