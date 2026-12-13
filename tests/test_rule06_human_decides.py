"""Rule 6: no customer message and no production change without a recorded human decision or a rule
approved in advance."""
from conftest import APPROVER, PLANNER, REP, email_main


def test_every_customer_message_names_its_authority(stack):
    email_main(stack)
    m = stack.tick()["messages"][0]
    assert not stack.get("/notifications?factory_id=FAC-A"), "an answer to staff is not a customer message"
    hid = stack.get(f"/answers/{m['answer_id']}")["hold_id"]
    r = stack.post(f"/holds/{hid}/send-offer", {}, REP, ok=False)
    assert r.status_code == 422, "a decision needs a reason"
    r = stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked"}, {}, ok=False)
    assert r.status_code in (401, 403, 422), "and a named person"
    o = stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked"}, REP).json()
    stack.post(f"/holds/{hid}/accept", {"reason": "accepted by email"}, REP)
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-15T06:00:00+05:30",
                                                              "end": "2026-12-16T22:00:00+05:30", "reason": "breakdown"})
    stack.tick()
    decisions = {d["id"] for d in stack.get("/decisions?factory_id=FAC-A")}
    for n in stack.get("/notifications?factory_id=FAC-A"):
        a = n["authorised_by"]
        assert (a.startswith("decision:") and a[9:] in decisions) or a.startswith("rule:"), n
        if n["kind"] in ("OFFER", "CONFIRMED", "DATE_CHANGED"):
            assert a.startswith("decision:")
    assert o["decision_id"] in decisions


def test_production_changes_only_after_a_planners_decision(stack):
    imp = next(i for i in stack.get("/impacts?factory_id=FAC-A&status=OPEN"))
    prod_events = lambda: [e for e in stack.h.get(stack.svc("production") + "/events", params={"after_seq": 0}).json()["events"]
                           if e["source"] == "engine"]
    before = len(prod_events())
    r = stack.post(f"/impacts/{imp['id']}/decide", {"proposal_id": "P2", "reason": "x"}, REP, ok=False)
    assert r.status_code == 403, "a sales rep cannot change production"
    r = stack.post(f"/impacts/{imp['id']}/decide", {"proposal_id": "P2", "reason": ""}, PLANNER, ok=False)
    assert r.status_code == 422
    assert len(prod_events()) == before, "nothing moved while no one had decided"
    d = stack.post(f"/impacts/{imp['id']}/decide", {"proposal_id": "P2", "reason": "use line 1"}, PLANNER).json()
    assert len(prod_events()) > before
    dec = next(x for x in stack.get("/decisions?factory_id=FAC-A") if x["id"] == d["decision_id"])
    assert dec["decided_by"] == "Vikram (planner)" and dec["role"] == "planner" and dec["reason"] == "use line 1"
    again = stack.post(f"/impacts/{imp['id']}/decide", {"proposal_id": "P1", "reason": "change my mind"}, PLANNER, ok=False)
    assert again.status_code == 409, "a decided impact is not decided twice"


def test_overriding_the_data_is_routed_to_an_approver(stack):
    eid = stack.get("/enquiries?factory_id=FAC-A")[-1]["id"]
    r = stack.post(f"/enquiries/{eid}/override", {"date": "2026-12-15", "reason": "Ravi promised the 15th"}, REP).json()
    assert r["status"] == "DECLINED_AND_ROUTED" and r["routed_to"] == "approver"
    bad = stack.post(f"/approvals/{r['approval_id']}/decide", {"decision": "APPROVED", "reason": "ok"}, REP, ok=False)
    assert bad.status_code == 403
    ok = stack.post(f"/approvals/{r['approval_id']}/decide", {"decision": "REJECTED", "reason": "no capacity"}, APPROVER).json()
    assert ok["status"] == "REJECTED" and ok["decision_id"]
