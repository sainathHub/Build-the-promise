"""Rule 8: a customer sees only their own orders, and only the fields they are entitled to."""
import json
from pathlib import Path

from conftest import PLANNER, REP, email_main

ROOT = Path(__file__).resolve().parent.parent
CUSTOMERS = {c["id"]: c["name"] for c in json.load(open(ROOT / "seed/factory_a/bundle.json"))["erp"]["customers"]}
ALLOWED = {"customer_id", "order_ref", "product", "qty", "unit", "committed_date", "status", "message", "as_of",
           "information_age_minutes", "last_checked_at"}


def _setup_change(stack):
    email_main(stack)
    m = stack.tick()["messages"][0]
    hid = stack.get(f"/answers/{m['answer_id']}")["hold_id"]
    stack.post(f"/holds/{hid}/send-offer", {"reason": "asked"}, REP)
    stack.post(f"/holds/{hid}/accept", {"reason": "accepted"}, REP)
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-15T06:00:00+05:30",
                                                              "end": "2026-12-16T22:00:00+05:30", "reason": "Gearbox failure"})
    imp = stack.tick()["impact"]["impact_id"]
    stack.post(f"/impacts/{imp}/decide", {"proposal_id": "P2", "reason": "line 1"}, PLANNER)
    stack.tick()


def test_each_customer_sees_only_their_own_orders_and_allowed_fields(stack):
    _setup_change(stack)
    for cid, name in CUSTOMERS.items():
        rows = stack.h.get(stack.svc("feed") + "/me/orders", headers={"X-Customer-Token": f"fac-a-{cid.lower()}"}).json()
        for r in rows:
            assert r["customer_id"] == cid
            assert set(r) <= ALLOWED, set(r) - ALLOWED
            text = json.dumps(r)
            for other_id, other in CUSTOMERS.items():
                if other_id != cid:
                    assert other not in text, (cid, other)
            for internal in ("cost", "INR", "overtime", "Line 1", "Line 2", "Line 3", "WO-", "HOLD-", "likelihood"):
                assert internal not in r["message"], (cid, internal, r["message"])


def test_no_token_or_a_wrong_token_sees_nothing(stack):
    assert stack.h.get(stack.svc("feed") + "/me/orders").status_code == 401
    assert stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "guess"}).status_code == 401
    other = stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "fac-a-c002"}).json()[0]["order_ref"]
    assert stack.h.get(stack.svc("feed") + f"/me/orders/{other}", params={"token": "fac-a-c001"}).status_code == 404


def test_the_feed_refuses_anything_outside_the_whitelist_even_from_the_engine(stack):
    url = stack.svc("feed") + "/factories/FAC-A/orders/X-1"
    view = {"customer_id": "C001", "order_ref": "X-1", "product": "p", "qty": 1, "unit": "pcs", "committed_date": None,
            "status": "CONFIRMED", "message": "", "as_of": "2026-12-14T16:40:00+05:30"}
    assert stack.h.put(url, json=view).status_code == 403, "only the engine may write"
    hdr = {"X-Service-Token": "engine-service-token"}
    assert stack.h.put(url, json=view | {"unit_cost": 512}, headers=hdr).status_code == 422
    assert stack.h.put(url, json=view | {"other_customers_affected": ["C002"]}, headers=hdr).status_code == 422
    assert stack.h.put(url, json=view, headers=hdr).status_code == 200


def test_customer_messages_sent_by_email_carry_only_that_customers_order(stack):
    for n in stack.get("/notifications?factory_id=FAC-A"):
        body = n["email"]["body"]
        for other_id, other in CUSTOMERS.items():
            if other_id != n["customer_id"]:
                assert other not in body
