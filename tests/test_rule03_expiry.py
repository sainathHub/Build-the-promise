"""Rule 3: an unaccepted offer expires and its capacity becomes free again, even before any sweeper runs."""
from conftest import REP


def _held(stack):
    c = stack.get("/capacity?factory_id=FAC-A&days=40")
    return sum(d["held"] for days in c["lines"].values() for d in days)


def test_provisional_hold_lapses_at_its_expiry(stack):
    r = stack.ask("FG-FLEX-48", 160, "2026-12-24", customer="C005")
    assert r["hold"]["expires_at"] == "2026-12-14T18:40:00+05:30"           # 120 minutes, factory policy
    assert _held(stack) > 0
    stack.advance(119)
    assert _held(stack) > 0
    stack.advance(2)
    assert _held(stack) == 0, "expired at read time, before the sweeper"
    hid = r["hold"]["id"]
    assert stack.get(f"/holds/{hid}")["status"] == "PROVISIONAL"            # not yet swept ...
    assert hid in stack.tick()["expired"]
    assert stack.get(f"/holds/{hid}")["status"] == "EXPIRED"                # ... and the record says why
    resp = stack.post(f"/holds/{hid}/send-offer", {"reason": "late"}, REP, ok=False)
    assert resp.status_code == 409


def test_sent_offer_lapses_after_its_validity_and_cannot_be_accepted(stack):
    r = stack.ask("FG-JAW-75", 60, "2027-01-20", customer="C003")
    hid = r["hold"]["id"]
    o = stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked"}, REP).json()
    assert o["status"] == "OFFERED" and o["valid_until"]
    stack.advance(48 * 60 + 1)
    resp = stack.post(f"/holds/{hid}/accept", {"reason": "too late"}, REP, ok=False)
    assert resp.status_code == 409
    assert _held(stack) == 0
    stack.tick()
    assert stack.get(f"/holds/{hid}")["status"] == "EXPIRED"


def test_asking_again_replaces_the_previous_hold_for_the_same_enquiry(stack):
    r1 = stack.post("/enquiries", {"factory_id": "FAC-A", "customer_id": "C004", "item_id": "FG-FLEX-48", "qty": 50,
                                   "unit": "pcs", "requested_date": "2027-02-10"}, REP).json()
    eid = r1["enquiry_id"]
    a1 = stack.post(f"/enquiries/{eid}/answer", {}, REP).json()
    a2 = stack.post(f"/enquiries/{eid}/answer", {}, REP).json()
    assert a1["hold"]["id"] in a2["hold"]["released_previous"]
    statuses = {h["id"]: h["status"] for h in stack.get(f"/enquiries/{eid}")["holds"]}
    assert list(statuses.values()).count("PROVISIONAL") == 1
