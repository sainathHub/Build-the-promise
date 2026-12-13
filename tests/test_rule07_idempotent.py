"""Rule 7: every write can be repeated safely, and nothing already recorded is rewritten."""
from conftest import PLANNER, REP, START, email_main


def test_the_same_email_three_ways_is_one_enquiry(stack):
    body = "Please send 120 sleeve coupling 75 by 8 Jan 2027. Regards, Deccan Conveyors"
    assert not stack.mail("D-1", body, sender="buyer@deccan.example").get("duplicate")
    assert stack.mail("D-1", body, sender="buyer@deccan.example")["duplicate"] is True
    stack.mail("D-2", body, sender="buyer@deccan.example")
    stack.mail("D-3", "Anil here, forwarding.\n\n---------- Forwarded message ---------\nFrom: Deccan Buyer <buyer@deccan.example>\n"
                      "Subject: order\n\n" + body, sender="anil@factory-a.example", kind="INTERNAL_FORWARD")
    msgs = stack.tick()["messages"]
    assert [m["outcome"] for m in msgs] == ["CREATED", "DUPLICATE", "DUPLICATE"]
    assert len({m["enquiry_id"] for m in msgs}) == 1
    assert stack.tick()["messages"] == [], "a second pass reads nothing again"
    holds = stack.get(f"/enquiries/{msgs[0]['enquiry_id']}")["holds"]
    assert len(holds) == 1


def test_accepting_twice_creates_one_order(stack):
    email_main(stack)
    m = stack.tick()["messages"][0]
    hid = stack.get(f"/answers/{m['answer_id']}")["hold_id"]
    stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked"}, REP)
    a1 = stack.post(f"/holds/{hid}/accept", {"reason": "accepted"}, REP).json()
    a2 = stack.post(f"/holds/{hid}/accept", {"reason": "accepted (clicked twice)"}, REP).json()
    assert a2["commitment_id"] == a1["commitment_id"] and a2.get("duplicate")
    sos = [s for s in stack.h.get(stack.svc("erp") + "/sales-orders", params={"status": "open"}).json() if s.get("hold_id") == hid
           or s["id"] == a1["sales_order"]]
    assert len(sos) == 1
    r = stack.h.post(stack.svc("erp") + "/quotations", json={"enquiry_ref": "X", "customer_id": "C001", "item_id": "FG-JAW-60", "qty": 1,
                                                            "unit": "pcs", "unit_price": 1, "currency": "INR", "delivery_date": "2027-01-01",
                                                            "valid_until": START}, headers={"Idempotency-Key": "K1"}).json()
    r2 = stack.h.post(stack.svc("erp") + "/quotations", json={"enquiry_ref": "X", "customer_id": "C001", "item_id": "FG-JAW-60", "qty": 1,
                                                             "unit": "pcs", "unit_price": 1, "currency": "INR", "delivery_date": "2027-01-01",
                                                             "valid_until": START}, headers={"Idempotency-Key": "K1"}).json()
    assert r["id"] == r2["id"]


def test_past_answers_and_dates_are_never_rewritten_and_replay_exactly(stack):
    ans_id = stack.get("/answers?factory_id=FAC-A")[-1]["id"]
    before = stack.get(f"/answers/{ans_id}")
    stack.advance(15)
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-15T06:00:00+05:30",
                                                              "end": "2026-12-16T22:00:00+05:30", "reason": "breakdown"})
    t = stack.tick()
    d = stack.post(f"/impacts/{t['impact']['impact_id']}/decide", {"proposal_id": "P2", "reason": "line 1"}, PLANNER).json()
    after = stack.get(f"/answers/{ans_id}")
    assert after["result"] == before["result"] and after["wording"] == before["wording"]
    rp = stack.get(f"/answers/{ans_id}/replay")
    assert rp["verification"]["identical"] is True
    assert rp["wording_as_given"] == before["wording"]
    for c in d["committed_dates_changed"]:
        vs = stack.get(f"/commitments/{c['commitment_id']}")["versions"]
        assert vs[0]["committed_date"] == c["from"] and vs[-1]["committed_date"] == c["to"], "history is appended"
        assert len(vs) >= 2
    n_before = len(stack.get("/notifications?factory_id=FAC-A"))
    stack.tick()
    stack.tick()
    assert len(stack.get("/notifications?factory_id=FAC-A")) == n_before, "re-running the watcher sends nothing twice"
