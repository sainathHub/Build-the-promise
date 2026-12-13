"""Rule 4: likelihood is a number, and it is checked against history the model did not see."""


def test_likelihood_is_a_probability_with_its_evidence(stack):
    r = stack.whatif("FG-JAW-60", 250, "2026-12-20", customer="C001")
    lk = r["likelihood"]
    for k in ("offered_date", "earliest_date", "requested_date"):
        assert 0.0 <= lk[k] <= 1.0
    assert lk["sample_size"] and all(n > 0 for n in lk["sample_size"].values())
    assert lk["event"].startswith("complete quantity delivered")
    assert lk["earliest_date"] <= lk["offered_date"], "a later date can only be as likely or more"


def test_more_slack_gives_higher_likelihood(stack):
    p = [stack.whatif("FG-FLEX-48", 60, d)["likelihood"]["offered_date"] for d in ("2026-12-21", "2026-12-28", "2027-01-11")]
    assert p == sorted(p) and p[-1] > p[0]


def test_line_with_worse_history_gets_lower_likelihood(stack):
    cal = stack.get("/likelihood/calibration?factory_id=FAC-A")
    pl = cal["per_line_slack0"]
    # L2 is late more often than L1 in the seeded history; predictions must order them the same way
    assert pl["L1"]["actual_on_time"] > pl["L2"]["actual_on_time"]
    assert pl["L1"]["predicted_on_time"] > pl["L2"]["predicted_on_time"]


def test_calibration_beats_one_factory_wide_rate_on_later_history(stack):
    cal = stack.get("/likelihood/calibration?factory_id=FAC-A")
    assert cal["train_period"][1] <= cal["test_period"][0], "time split: scored only on later jobs"
    assert cal["brier_score"] < cal["brier_baseline_constant_rate"]
    for b in cal["reliability"]:
        if b["n"] >= 50:
            assert abs(b["mean_predicted"] - b["observed_rate"]) < 0.15, b
    pl = cal["per_line_slack0"]
    for line in ("L1", "L3"):
        assert abs(pl[line]["predicted_on_time"] - pl[line]["actual_on_time"]) < 0.08, (line, pl[line])
    # Known limitation, stated rather than tuned away: Line 2 was worse in Oct-Nov (festival season), which falls
    # in the scoring window. A year-long fit over-predicts it there; the check makes that visible.
    assert pl["L2"]["predicted_on_time"] > pl["L2"]["actual_on_time"]


def test_no_certainty_from_a_small_clean_history(stack):
    r = stack.whatif("VB-BALL-25", 60, "2027-01-06", customer="B01", factory="FAC-B")
    assert r["likelihood"]["offered_date"] < 1.0
