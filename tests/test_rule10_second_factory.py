"""Rule 10: another factory — its own ids, calendar, time zone, lines and history — is loaded through the
documented interfaces and answered with no code change."""
import copy
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RENAME = {"FAC-B": "FAC-C", "VA": "C-ASM", "VT": "C-TEST", "CAL-B": "CAL-C"}


def _rename(x):
    if isinstance(x, dict):
        return {k: _rename(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_rename(v) for v in x]
    return RENAME.get(x, x) if isinstance(x, str) else x


def make_factory_c(tmp: Path) -> Path:
    b = _rename(copy.deepcopy(json.load(open(ROOT / "seed/factory_b/bundle.json"))))
    b["factory"].update(name="Pump Works (Factory C)", timezone="America/Chicago", currency="USD")
    b["production"]["calendars"] = [{"id": "CAL-C", "name": "Tue-Thu, half day", "holidays": ["2026-12-24"],
                                     "shifts": [{"weekdays": [1, 2, 3], "start": "08:00", "end": "12:00"}]}]
    p = tmp / "factory_c.json"
    p.write_text(json.dumps(b))
    return p


def test_seed_factory_b_answers_on_its_own_week(stack):
    r = stack.whatif("VB-BALL-25", 60, "2027-01-06", customer="B01", factory="FAC-B")
    assert r["status"].startswith("CAN_PROMISE")
    for op in r["plan"]["operations"]:
        for c in op["claims"]:
            assert date.fromisoformat(c["day"]).weekday() in (6, 0, 1, 2, 3), "Sun-Thu only"


def test_a_third_factory_loads_through_the_interfaces_and_is_answered(stack, tmp_path):
    before_b = stack.whatif("VB-BALL-25", 60, "2027-01-06", customer="B01", factory="FAC-B")
    path = make_factory_c(tmp_path)
    urls = [f"--{k}={stack.svc(k if k != 'customer-feed' else 'feed').split('/factories')[0]}"
            for k in ("erp", "production", "mailbox", "customer-feed")]
    out = subprocess.run([sys.executable, "-m", "scripts.load_factory", str(path), f"--engine={stack.E}", *urls],
                         cwd=ROOT, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    assert "FAC-C" in [f["id"] for f in stack.get("/factories")]
    r = stack.whatif("VB-BALL-25", 60, "2027-01-20", customer="B01", factory="FAC-C")
    assert r["status"].startswith("CAN_PROMISE")
    for op in r["plan"]["operations"]:
        assert op["line_id"] in ("C-ASM", "C-TEST")
        for c in op["claims"]:
            assert date.fromisoformat(c["day"]).weekday() in (1, 2, 3) and c["day"] != "2026-12-24"
            assert c["minutes"] <= 240 + 1e-6
    assert date.fromisoformat(r["earliest_full_delivery"]).weekday() in (1, 2, 3)
    # the email path and the customer feed work for it too
    stack.mail("C-1", "Please quote 30 ball valve DN25 by 3 Feb 2027.", sender="procurement@dune.example", factory="FAC-C")
    msg = stack.tick("FAC-C")["messages"][0]
    assert msg["outcome"] == "CREATED" and msg.get("answer_id")
    assert stack.h.get(stack.svc("feed") + "/me/orders", params={"token": "fac-c-b01"}).status_code == 200
    # and the other factories are untouched
    after_b = stack.whatif("VB-BALL-25", 60, "2027-01-06", customer="B01", factory="FAC-B")
    assert after_b["earliest_full_delivery"] == before_b["earliest_full_delivery"]
