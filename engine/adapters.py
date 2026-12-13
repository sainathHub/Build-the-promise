"""The only code that talks to the stand-ins. A real ERP, MES or mail server would
replace a stand-in by replacing one of these clients, not the planning logic."""
from __future__ import annotations

import json

import httpx

from engine.config import DEFAULT_URLS, FEED_SERVICE_TOKEN
from engine.db import db


class ServiceError(RuntimeError):
    pass


class Client:
    def __init__(self, base: str, factory_id: str):
        self.base = base.rstrip("/")
        self.f = factory_id
        self.http = httpx.Client(timeout=30)

    def _req(self, method: str, path: str, **kw):
        url = f"{self.base}{path}"
        try:
            r = self.http.request(method, url, **kw)
        except httpx.HTTPError as e:
            raise ServiceError(f"{method} {url}: {e}") from e
        if r.status_code >= 400:
            raise ServiceError(f"{method} {url}: {r.status_code} {r.text[:300]}")
        return r.json()

    def get(self, path: str, **params):
        return self._req("GET", path, params={k: v for k, v in params.items() if v is not None})

    def post(self, path: str, body: dict, key: str | None = None):
        return self._req("POST", path, json=body, headers={"Idempotency-Key": key} if key else {})

    def patch(self, path: str, body: dict, key: str | None = None):
        return self._req("PATCH", path, json=body, headers={"Idempotency-Key": key} if key else {})

    def put(self, path: str, body: dict, headers: dict | None = None):
        return self._req("PUT", path, json=body, headers=headers or {})

    def events(self, after_seq: int) -> dict:
        return self.get(f"/factories/{self.f}/events", after_seq=after_seq)


class ERP(Client):
    def items(self): return self.get(f"/factories/{self.f}/items")
    def bom(self): return self.get(f"/factories/{self.f}/bom")
    def stock(self): return self.get(f"/factories/{self.f}/stock")
    def purchase_orders(self): return self.get(f"/factories/{self.f}/purchase-orders")
    def prices(self, item_id=None, on=None): return self.get(f"/factories/{self.f}/prices", item_id=item_id, on=on)
    def customers(self): return self.get(f"/factories/{self.f}/customers")
    def resolve_customer(self, email: str):
        try:
            return self.get(f"/factories/{self.f}/customers/resolve", email=email)
        except ServiceError:
            return None
    def open_orders(self): return self.get(f"/factories/{self.f}/sales-orders", status="open")
    def sales_order(self, so_id: str):
        return next((s for s in self.get(f"/factories/{self.f}/sales-orders") if s["id"] == so_id), None)
    def save_quotation(self, body, key): return self.post(f"/factories/{self.f}/quotations", body, key)
    def create_sales_order(self, body, key): return self.post(f"/factories/{self.f}/sales-orders", body, key)
    def update_sales_order(self, so_id, body): return self.patch(f"/factories/{self.f}/sales-orders/{so_id}", body)


class Production(Client):
    def factory(self): return self.get(f"/factories/{self.f}")
    def list(self, kind: str): return self.get(f"/factories/{self.f}/{kind}")
    def open_work_orders(self): return self.get(f"/factories/{self.f}/work-orders", status="open")
    def history(self): return self.get(f"/factories/{self.f}/history")
    def create_work_order(self, body, key): return self.post(f"/factories/{self.f}/work-orders", body, key)
    def update_work_order(self, wo_id, body, key=None): return self.patch(f"/factories/{self.f}/work-orders/{wo_id}", body, key)
    def apply_overtime(self, body, key): return self.post(f"/factories/{self.f}/overtime", body, key)


class Mailbox(Client):
    def message(self, mid): return self.get(f"/factories/{self.f}/messages/{mid}")
    def thread(self, tid): return self.get(f"/factories/{self.f}/threads/{tid}")
    def send(self, body, key): return self.post(f"/factories/{self.f}/outbound", body, key)


class Feed(Client):
    def _h(self): return {"X-Service-Token": FEED_SERVICE_TOKEN}
    def register_customer(self, customer_id, display_name, token):
        return self.put(f"/factories/{self.f}/customers/{customer_id}", {"display_name": display_name, "token": token}, self._h())
    def put_order(self, view: dict):
        return self.put(f"/factories/{self.f}/orders/{view['order_ref']}", view, self._h())
    def heartbeat(self):
        return self._req("POST", f"/factories/{self.f}/heartbeat", headers=self._h())


class FactoryClients:
    def __init__(self, factory_id: str, urls: dict):
        self.factory_id = factory_id
        self.erp = ERP(urls["erp"], factory_id)
        self.production = Production(urls["production"], factory_id)
        self.mailbox = Mailbox(urls["mailbox"], factory_id)
        self.feed = Feed(urls["customer_feed"], factory_id)


_cache: dict[str, FactoryClients] = {}


def clients(factory_id: str) -> FactoryClients:
    row = db.conn().execute("SELECT urls FROM factories WHERE id=?", (factory_id,)).fetchone()
    if not row:
        raise KeyError(f"factory {factory_id} is not registered")
    urls = DEFAULT_URLS | json.loads(row["urls"])
    key = factory_id + json.dumps(urls, sort_keys=True)
    if key not in _cache:
        _cache[key] = FactoryClients(factory_id, urls)
    return _cache[key]


def registered_factories() -> list[str]:
    return [r["id"] for r in db.conn().execute("SELECT id FROM factories ORDER BY id").fetchall()]
