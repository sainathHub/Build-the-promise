"""Every test module gets its own running system: four stand-ins and the engine, on their own ports,
with their own data folder, the clock frozen at Monday 2026-12-14 16:40 and the background worker off
(tests call /admin/tick so every step is deterministic). Tests talk to it only through HTTP."""
from __future__ import annotations

import itertools
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
START = "2026-12-14T16:40:00+05:30"
_ports = itertools.count(int(os.environ.get("TEST_PORT_BASE", "8810")), 10)

REP = {"X-User": "Asha (sales)", "X-Role": "sales_rep"}
REP2 = {"X-User": "Rohan (sales)", "X-Role": "sales_rep"}
PLANNER = {"X-User": "Vikram (planner)", "X-Role": "planner"}
APPROVER = {"X-User": "Meera (approver)", "X-Role": "approver"}


class Stack:
    def __init__(self, base: int, var: str):
        self.base, self.var = base, var
        self.E = f"http://127.0.0.1:{base}"
        self.h = httpx.Client(timeout=120)

    def svc(self, name: str, factory: str = "FAC-A") -> str:
        port = {"mailbox": 1, "erp": 2, "production": 3, "feed": 4}[name]
        return f"http://127.0.0.1:{self.base + port}" + (f"/factories/{factory}" if name != "feed" else "")

    def get(self, path, **kw):
        r = self.h.get(self.E + path, **kw)
        r.raise_for_status()
        return r.json()

    def post(self, path, json=None, headers=None, ok=True):
        r = self.h.post(self.E + path, json=json, headers=headers)
        if ok:
            assert r.status_code < 400, (r.status_code, r.text)
        return r

    def tick(self, factory="FAC-A") -> dict:
        return self.post(f"/admin/tick?factory_id={factory}").json()[factory]

    def advance(self, minutes: float) -> str:
        return self.post("/admin/clock", {"advance_minutes": minutes}).json()["now"]

    def mail(self, message_id, body, sender="Priya Menon <buyer@nilgiri.example>", factory="FAC-A", **extra):
        return self.h.post(self.svc("mailbox", factory) + "/messages",
                           json={"message_id": message_id, "sender": sender, "subject": "Enquiry", "body": body} | extra).json()

    def ask(self, item_id, qty, date, customer="C002", headers=REP, factory="FAC-A", unit="pcs"):
        return self.post("/promise-checks", {"factory_id": factory, "customer_id": customer, "item_id": item_id, "qty": qty,
                                             "unit": unit, "requested_date": date}, headers).json()

    def whatif(self, item_id, qty, date, customer="C002", factory="FAC-A", unit="pcs"):
        return self.post("/what-if", {"factory_id": factory, "customer_id": customer, "item_id": item_id, "qty": qty,
                                      "unit": unit, "requested_date": date}, REP).json()


def start_stack() -> tuple[Stack, subprocess.Popen]:
    base = next(_ports)
    var = tempfile.mkdtemp(prefix="promise-test-")
    env = os.environ | {"PORT_BASE": str(base), "PROMISE_VAR": var, "ENGINE_WORKER": "off", "LLM_ENABLED": "false",
                        "PYTHONPATH": str(ROOT)}
    for k in ("MAILBOX_URL", "ERP_URL", "PRODUCTION_URL", "FEED_URL", "ENGINE_URL"):
        env.pop(k, None)
    subprocess.run([sys.executable, "-c", f"from common import clock; clock.freeze('{START}')"], cwd=ROOT, env=env, check=True)
    out = open(Path(var) / "run.out", "w")
    p = subprocess.Popen([sys.executable, "run.py"], cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT)
    deadline = time.time() + 90
    while time.time() < deadline:
        txt = (Path(var) / "run.out").read_text()
        if "FAC-B: registered" in txt:
            return Stack(base, var), p
        if p.poll() is not None:
            raise RuntimeError("stack failed to start:\n" + txt)
        time.sleep(0.3)
    p.terminate()
    raise RuntimeError("stack did not start in time:\n" + (Path(var) / "run.out").read_text())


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
