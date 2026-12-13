"""Pure functions, no services: the parser, the likelihood maths and the number guard on wording."""
import json
from datetime import date
from pathlib import Path

from engine.interpret import llm
from engine.interpret.parser import parse
from engine.likelihood.model import fit_from_delays, prob_within

ROOT = Path(__file__).resolve().parent.parent
CAT = [i for i in json.load(open(ROOT / "seed/factory_a/bundle.json"))["erp"]["items"] if i["kind"] == "FINISHED"]
MON = date(2026, 12, 14)


def test_parser_reads_the_brief_enquiry_and_separates_the_claimed_date():
    p = parse("We need 250 of the 60mm coupling by the 20th. Ravi already confirmed the 15th was possible, "
              "so the 20th should be easy. Please confirm today.", MON, CAT)
    assert p["product"]["status"] == "MATCHED" and p["product"]["item"]["id"] == "FG-JAW-60"
    assert p["quantity"] == 250
    assert p["requested_date"] == date(2026, 12, 20), "the 15th is a claim, not the request"
    assert p["previous_promise_claim"]["date"] == "2026-12-15" and p["previous_promise_claim"]["person"] == "Ravi"


def test_parser_does_not_read_a_size_in_the_product_name_as_a_quantity():
    p = parse("Please quote 40 of the flexible coupling 48mm by 8 Jan 2027", MON, CAT)
    assert p["quantity"] == 40 and p["product"]["item"]["id"] == "FG-FLEX-48" and p["requested_date"] == date(2027, 1, 8)


def test_parser_flags_more_than_one_product_instead_of_guessing():
    p = parse("We need 100 jaw coupling 60mm and 50 jaw coupling 75mm by 5 Jan", MON, CAT)
    assert p["product"]["status"] == "MULTIPLE" and p["quantity"] is None


def test_likelihood_is_shrunk_toward_the_pool_and_keeps_an_unseen_tail():
    rows = [("A", "d", 0)] * 30 + [("B", "d", 0)] * 3   # line B: 3 jobs, all on time
    t = fit_from_delays(rows, k=20)
    p_b = prob_within(t, ["B"], 0)
    assert p_b < 1.0, "three on-time jobs must not give certainty"
    assert prob_within(t, ["A"], 0) < 1.0


def test_more_slack_never_lowers_the_likelihood():
    rows = [("L", "d", d) for d in [0] * 20 + [1] * 8 + [2] * 5 + [4] * 2]
    t = fit_from_delays(rows, k=20)
    ps = [prob_within(t, ["L"], s) for s in range(6)]
    assert ps == sorted(ps)
    assert prob_within(t, ["L", "L"], 1) <= prob_within(t, ["L"], 1), "two operations can only be later than one"


def test_wording_that_changes_a_number_is_rejected(monkeypatch):
    monkeypatch.setenv("LLM_ENABLED", "true")
    template = "Yes: 250 pcs by 2026-12-20, likelihood 51%."
    llm.use_fake("adversarial")
    text, src = llm.word({}, "customer", template)
    assert text == template and src.startswith("template (model output rejected")
    llm.use_fake("agreeable")
    text, src = llm.word({}, "customer", template)
    assert text != template and "250" in text and src.startswith("llm:")
    llm.use_fake("refusing")
    assert llm.word({}, "customer", template) == (template, "template")
    llm.use_fake(None)
    monkeypatch.setenv("LLM_ENABLED", "false")
    assert llm.word({}, "customer", template) == (template, "template")
