"""Rule 5: when a committed date is in doubt or changes, the customer hears within 15 minutes of the
system learning about it, and the customer view shows how fresh the information is."""
from datetime import datetime

from conftest import PLANNER, REP, email_main
from common.clock import parse as _p


def _mins(a, b):
    return (_p(b) - _p(a)).total_seconds() / 60


def _committed_main(stack):
    email_main(stack)
    m = stack.tick()["messages"][0]
    hid = stack.get(f"/answers/{m['answer_id']}")["hold_id"]
    stack.advance(5)
    stack.post(f"/holds/{hid}/send-offer", {"reason": "customer asked for confirmation today"}, REP)
    stack.advance(5)
    return stack.post(f"/holds/{hid}/accept", {"reason": "accepted by email", "customer_reference": "NIL-PO-7781"}, REP).json()


def test_line_down_customers_told_within_15_minutes_then_new_date_after_decision(stack):
    acc = _committed_main(stack)
    com = acc["commitment_id"]
    stack.advance(5)                                                      # 16:55
    stack.h.post(stack.svc("production") + "/downtime", json={"line_id": "L2", "start": "2026-12-15T06:00:00+05:30",
                                                              "end": "2026-12-16T22:00:00+05:30", "reason": "Gearbox failure"})
    t = stack.tick()
    imp = t["impact"]
    assert imp["status"] == "OPEN" and "SO-00201" in imp["at_risk"]
    notes = [n for n in stack.get("/notifications?factory_id=FAC-A") if n["kind"] == "UNDER_REVIEW"]
    assert notes and all(n["status"] == "SENT" for n in notes)
    for n in notes:
        assert _mins(n["detected_at"], n["due_at"]) == 15
        assert _mins(n["detected_at"], n["sent_at"]) <= 15
    assert not [n for n in stack.get("/notifications?factory_id=FAC-A") if n["kind"] == "DATE_CHANGED"], \
        "no new date is promised before a person decides"
    feed = stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "fac-a-c001"}).json()
    row = next(o for o in feed if o["order_ref"] == "SO-00201")
    assert row["status"] == "UNDER_REVIEW" and row["committed_date"] == "2026-12-20"
    assert row["information_age_minutes"] is not None
    stack.advance(10)                                                     # 17:05, planner decides
    d = stack.post(f"/impacts/{imp['impact_id']}/decide", {"proposal_id": "P2", "reason": "move assembly to line 1"}, PLANNER).json()
    stack.tick()
    changed = {c["commitment_id"]: c for c in d["committed_dates_changed"]}
    for n in stack.get("/notifications?factory_id=FAC-A"):
        if n["kind"] == "DATE_CHANGED":
            assert n["commitment_id"] in changed
            assert n["status"] == "SENT" and _mins(n["detected_at"], n["sent_at"]) <= 15
            assert n["authorised_by"] == "decision:" + d["decision_id"]
    if com in changed:
        row = next(o for o in stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "fac-a-c001"}).json()
                   if o["order_ref"] == "SO-00201")
        assert row["status"] == "DATE_CHANGED" and row["committed_date"] == changed[com]["to"]


def test_the_clock_starts_when_the_system_is_told_not_when_it_happened(stack):
    # SO-00006 is committed for 2026-12-16 and made by WO-00007 on Line 3. Its two-day slip happened at 16:30
    # but production only reports it now: the 15 minutes run from now, and the record keeps both times.
    told_at = stack.advance(20)
    stack.h.patch(stack.svc("production") + "/work-orders/WO-00007",
                  json={"delay_minutes": 1920, "occurred_at": "2026-12-14T16:30:00+05:30", "reason": "tool breakage"}).raise_for_status()
    stack.tick()
    n = [n for n in stack.get("/notifications?factory_id=FAC-A") if n["kind"] == "UNDER_REVIEW" and n["customer_id"]
         and n["detected_at"] >= told_at]
    com = next(c for c in stack.get("/commitments?factory_id=FAC-A") if c["sales_order_id"] == "SO-00006")
    mine = [x for x in n if x["commitment_id"] == com["id"]]
    assert mine, "the slipped order's customer is told"
    assert mine[0]["detected_at"] == told_at and _mins(mine[0]["detected_at"], mine[0]["sent_at"]) <= 15
    ev = [e for e in stack.h.get(stack.svc("production") + "/events", params={"after_seq": 0}).json()["events"]
          if e["type"] == "WORK_ORDER_LATE" and e["payload"].get("id", e["payload"].get("work_order_id")) == "WO-00007"]
    assert ev and ev[-1]["occurred_at"].startswith("2026-12-14T16:30") and ev[-1]["recorded_at"] == told_at


def test_feed_shows_how_old_the_information_is(stack):
    stack.advance(30)
    stack.tick()
    rows = stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "fac-a-c002"}).json()
    assert rows and all("information_age_minutes" in r and "last_checked_at" in r for r in rows)
