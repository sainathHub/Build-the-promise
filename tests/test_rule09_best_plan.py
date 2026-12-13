"""Rule 9: the best plan the data allows — the earliest date is really the earliest, the partial quantity is
really the most, stock is used before making, and proposals are compared on outcome and cost."""
from datetime import date, timedelta

from conftest import PLANNER, REP, email_main


def test_earliest_date_is_tight(stack):
    r = stack.whatif("FG-JAW-60", 250, "2026-12-31", customer="C001")
    e = date.fromisoformat(r["earliest_full_delivery"])
    assert stack.whatif("FG-JAW-60", 250, e.isoformat(), customer="C001")["can_meet_requested_date"] is True
    assert stack.whatif("FG-JAW-60", 250, (e - timedelta(days=1)).isoformat(), customer="C001")["can_meet_requested_date"] is False


def test_partial_quantity_by_the_requested_date_is_the_most_possible(stack):
    r = stack.whatif("FG-FLEX-48", 400, "2026-12-18")
    q = r["qty_by_requested_date"]
    assert r["can_meet_requested_date"] is False and 0 < q < 400
    assert stack.whatif("FG-FLEX-48", q, "2026-12-18")["can_meet_requested_date"] is True
    assert stack.whatif("FG-FLEX-48", q + 1, "2026-12-18")["can_meet_requested_date"] is False


def test_stock_is_used_before_making_a_shared_sub_component(stack):
    free = stack.get("/capacity?factory_id=FAC-A")["material"]["SUB-HUB-60"]["free_now"]
    assert free == 350
    small = stack.whatif("FG-JAW-60", 100, "2027-01-20", customer="C001")       # needs 200 hubs: all from stock
    assert not [o for o in small["plan"]["operations"] if o["item_id"] == "SUB-HUB-60"]
    big = stack.whatif("FG-JAW-60", 250, "2027-01-20", customer="C001")         # needs 500 hubs: 350 stock, 150 made
    hub = next(x for x in big["plan"]["material"] if x["item_id"] == "SUB-HUB-60")
    assert sum(s["qty"] for s in hub["sources"] if s["type"] == "stock") == free
    made = [o for o in big["plan"]["operations"] if o["item_id"] == "SUB-HUB-60"]
    assert len(made) == 1


def test_each_operation_takes_the_line_that_finishes_soonest(stack):
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-15T06:00:00+05:30",
                                                              "end": "2026-12-16T22:00:00+05:30", "reason": "breakdown"})
    r = stack.whatif("FG-JAW-60", 250, "2026-12-20", customer="C001")
    compared = 0
    for op in r["plan"]["operations"]:
        for alt in op["alternatives"]:
            if alt["finish"]:
                compared += 1
                assert op["finish"] < alt["finish"] or (op["finish"] == alt["finish"] and op["cost"] <= alt["cost"]), (op, alt)
    assert compared, "assembly can run on line 1 or line 2, so there is a comparison to check"


def test_proposals_state_outcome_cost_and_risk_and_dominate_doing_nothing(stack):
    email_main(stack)
    m = stack.tick()["messages"][0]
    t = stack.tick()
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-17T06:00:00+05:30",
                                                              "end": "2026-12-17T22:00:00+05:30", "reason": "second failure"})
    t = stack.tick()
    imp = stack.get(f"/impacts/{t['impact']['impact_id']}")
    props = {p["id"]: p for p in imp["report"]["proposals"]}
    p0 = props["P0"]
    assert p0["kind"] == "DO_NOTHING" and p0["protects"] == []
    assert p0["risk_of_doing_nothing"]["commitments_late"] == len(imp["report"]["at_risk"])
    for p in props.values():
        assert p["outcome_protected"] and "amount" in p["cost"] and p["cost"]["detail"]
        assert len(p["still_late"]) <= len(p0["still_late"])
        assert set(p["protects"]).isdisjoint(p["still_late"])
    assert any(p["protects"] for p in props.values() if p["id"] != "P0"), "at least one option protects someone"
