"""Rule 2: capacity and stock are never offered twice, including when two people ask at the same moment."""
import threading

from conftest import PLANNER, REP, REP2


def _cap(stack):
    return stack.get("/capacity?factory_id=FAC-A&days=40")


def _concurrent(stack, asks):
    out = [None] * len(asks)

    def run(i, a):
        out[i] = stack.h.post(stack.E + "/promise-checks", json=a[0], headers=a[1]).json()
    ts = [threading.Thread(target=run, args=(i, a)) for i, a in enumerate(asks)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def _req(item, qty, date, cust):
    return {"factory_id": "FAC-A", "customer_id": cust, "item_id": item, "qty": qty, "unit": "pcs", "requested_date": date}


def test_two_reps_asking_at_once_never_share_a_minute(stack):
    before = _cap(stack)
    res = _concurrent(stack, [(_req("FG-FLEX-48", 160, "2026-12-24", "C005"), REP),
                              (_req("FG-FLEX-48", 160, "2026-12-24", "C006"), REP2)])
    assert all(r["hold"]["status"] == "PROVISIONAL" for r in res)
    after = _cap(stack)
    for line, days in after["lines"].items():
        free0 = {d["day"]: d["free"] for d in before["lines"][line]}
        for d in days:
            assert d["held"] <= free0[d["day"]] + 0.5, (line, d)     # nothing held beyond what was free
            assert d["free"] >= 0
    # the two holds together claim exactly the sum of their own plans, no overlap
    held_total = sum(d["held"] for days in after["lines"].values() for d in days)
    plan_total = sum(c["minutes"] for r in res for op in r["plan"]["operations"] for c in op["claims"])
    assert abs(held_total - plan_total) < 1.0
    assert res[0]["earliest_full_delivery"] != res[1]["earliest_full_delivery"], "the second one is told a later date"


def test_a_burst_of_asks_for_the_same_stock_never_overcommits_it(stack):
    free_hubs = _cap(stack)["material"]["SUB-HUB-60"]["free_now"]
    res = _concurrent(stack, [(_req("FG-JAW-60", 200, "2027-01-29", f"C00{i}"), REP) for i in range(1, 7)])
    assert len({r["hold"]["id"] for r in res}) == 6
    m = _cap(stack)["material"]["SUB-HUB-60"]
    assert m["held"] <= free_hubs + 1e-6 and m["free_now"] >= -1e-6


def test_what_if_holds_nothing(stack):
    before = _cap(stack)
    stack.whatif("FG-GEAR-90", 50, "2027-01-15")
    assert _cap(stack)["lines"] == before["lines"]


def test_accepted_work_is_never_offered_again(stack):
    r = stack.ask("FG-FLEX-48", 100, "2027-02-26", customer="C007")
    hid = r["hold"]["id"]
    stack.post(f"/holds/{hid}/send-offer", {"reason": "customer wants it in writing"}, REP)
    before = _cap(stack)
    stack.post(f"/holds/{hid}/accept", {"reason": "PO received", "customer_reference": "PO-1"}, REP)
    after = _cap(stack)
    tot = lambda c, k: sum(d[k] for days in c["lines"].values() for d in days)
    assert tot(after, "held") < tot(before, "held"), "the hold is converted ..."
    assert tot(after, "work_orders") > tot(before, "work_orders"), "... into work orders that keep the capacity"
    assert abs(tot(after, "free") - tot(before, "free")) < 1.0, "free capacity does not come back"


def test_an_offer_overtaken_by_a_breakdown_cannot_be_accepted_until_answered_again(stack):
    r = stack.post("/enquiries", {"factory_id": "FAC-A", "customer_id": "C008", "item_id": "FG-FLEX-48", "qty": 120,
                                  "unit": "pcs", "requested_date": "2027-03-31"}, REP).json()
    eid = r["enquiry_id"]
    a = stack.post(f"/enquiries/{eid}/answer", {}, REP).json()
    hid = a["hold"]["id"]
    stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked"}, REP)
    days = sorted({c["day"] for o in a["plan"]["operations"] for c in o["claims"]})
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": days[0] + "T00:00:00+05:30",
                                                              "end": days[-1] + "T23:59:00+05:30", "reason": "breakdown"})
    refused = stack.post(f"/holds/{hid}/accept", {"reason": "customer said yes"}, REP, ok=False)
    assert refused.status_code == 409 and "no longer there" in refused.json()["detail"]
    again = stack.post(f"/enquiries/{eid}/answer", {}, REP).json()
    assert again["earliest_full_delivery"] > a["earliest_full_delivery"], "the new answer accounts for the lost days"
    stack.post(f"/holds/{again['hold']['id']}/send-offer", {"reason": "new date"}, REP)
    ok = stack.post(f"/holds/{again['hold']['id']}/accept", {"reason": "customer accepted the new date"}, REP).json()
    assert ok["status"] == "CONVERTED"
