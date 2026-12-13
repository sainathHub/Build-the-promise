"""Rule 1: the same numbers with the language model off. The model may only reword, or offer a second
reading that turns into a question; it never supplies a date, quantity or likelihood."""
from conftest import KEYS, REP, START


def _numbers(r):
    return {k: r.get(k) for k in KEYS}


def test_numbers_identical_off_agreeable_adversarial_refusing(stack):
    stack.post("/admin/llm", {"enabled": False})
    off = stack.whatif("FG-JAW-60", 250, "2026-12-20", customer="C001")
    assert off["wording_source"] == "template"
    for mode in ("agreeable", "adversarial", "refusing"):
        stack.post("/admin/llm", {"enabled": True, "fake": mode})
        on = stack.whatif("FG-JAW-60", 250, "2026-12-20", customer="C001")
        assert _numbers(on) == _numbers(off), mode
        if mode == "agreeable":
            assert on["wording_source"].startswith("llm:") and on["wording"] != off["wording"]
        else:
            assert on["wording"] == off["wording"], mode
    stack.post("/admin/llm", {"enabled": False, "fake": None})


def test_email_answer_is_the_same_with_the_model_off_and_on(stack):
    body = "Please quote 120 sleeve coupling 75 by 8 Jan 2027."
    stack.post("/admin/llm", {"enabled": False, "fake": None})
    stack.mail("R1-OFF", body, sender="buyer@deccan.example", received_at=START)
    m_off = stack.tick()["messages"][0]
    a_off = stack.get(f"/answers/{m_off['answer_id']}")
    stack.post(f"/holds/{a_off['hold_id']}/release", {"reason": "test: free it so the second reading sees the same factory"}, REP)
    stack.post("/admin/llm", {"enabled": True, "fake": "agreeable"})
    stack.mail("R1-ON", body, sender="buyer@konkan.example", received_at=START)
    m_on = stack.tick()["messages"][0]
    stack.post("/admin/llm", {"enabled": False, "fake": None})
    a_on = stack.get(f"/answers/{m_on['answer_id']}")
    assert _numbers(a_on["result"]) == _numbers(a_off["result"])
    assert a_off["wording_source"] == "template" and a_on["wording_source"].startswith("llm:")


def test_a_disagreeing_model_reading_becomes_a_question_not_a_number(stack):
    stack.post("/admin/llm", {"enabled": True, "fake": "adversarial"})   # it reads the quantity as 999
    stack.mail("R1-ADV", "We need 80 of the flexible coupling 48mm by 6 Jan 2027.", sender="buyer@tapti.example", received_at=START)
    m = stack.tick()["messages"][0]
    stack.post("/admin/llm", {"enabled": False, "fake": None})
    e = stack.get(f"/enquiries/{m['enquiry_id']}")
    assert e["status"] == "NEEDS_CLARIFICATION"
    assert e["request"]["qty"] == 80, "the parser's reading stands; the model's 999 is never used"
    assert any("999" in q["question"] for q in e["parse"]["questions"])
    assert not e.get("holds"), "nothing is held while the reading is in doubt"
