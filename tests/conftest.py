"""Every test module gets its own running system on its own ports and data folder, with the clock frozen
at Monday 2026-12-14 16:40 and the background worker off (tests call /admin/tick so each step is
deterministic). Tests talk to it only through HTTP."""
import pytest

from scripts.stack import APPROVER, PLANNER, REP, REP2, START, Stack, start_stack  # noqa: F401


@pytest.fixture(scope="module")
def stack():
    s, p = start_stack()
    yield s
    p.terminate()
    p.wait(timeout=20)


def email_main(stack: Stack, message_id="MSG-0440"):
    """The enquiry from the brief, as an email."""
    return stack.mail(message_id, "We need 250 of the 60mm coupling by the 20th. Ravi already confirmed the 15th was possible, "
                                  "so the 20th should be easy. Please confirm today.", received_at=START)


KEYS = ["status", "can_meet_requested_date", "earliest_full_delivery", "production_finish", "qty_by_requested_date",
        "offer", "likelihood", "plan"]
