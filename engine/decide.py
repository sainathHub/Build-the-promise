"""Recorded human decisions. Nothing reaches a customer or production without one,
unless a rule approved in advance (listed in the factory's policies) covers it."""
from __future__ import annotations

import json

from common import clock
from engine.db import next_id
from engine.promise.holds import audit

ROLES = {"sales_rep", "planner", "sales_head", "approver", "ops_head"}
CAN = {
    "SEND_OFFER": {"sales_rep", "sales_head", "approver"},
    "RECORD_ACCEPTANCE": {"sales_rep", "sales_head", "approver"},
    "PRODUCTION_CHANGE": {"planner", "approver", "ops_head"},
    "APPROVAL": {"approver", "ops_head", "sales_head", "planner"},
    "CLARIFY": {"sales_rep", "sales_head", "planner", "approver"},
    "ASK": {"sales_rep", "sales_head", "planner", "approver", "ops_head"},
}


class Forbidden(Exception):
    pass


def require(role: str, action: str) -> None:
    if role not in CAN[action]:
        raise Forbidden(f"role '{role}' may not {action.lower().replace('_', ' ')}; allowed: {sorted(CAN[action])}")


def record(c, factory_id: str, kind: str, subject_id: str, actor: str, role: str, decision: str, reason: str,
           payload: dict | None = None, rule_id: str | None = None) -> str:
    if not actor or not reason:
        raise ValueError("a decision needs the person's name and a reason")
    did = next_id(c, "DEC")
    c.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?,?,?)",
              (did, factory_id, kind, subject_id, actor, role, decision, reason, rule_id, json.dumps(payload or {}, default=str), clock.now_iso()))
    audit(c, factory_id, actor, f"DECISION_{kind}", subject_id, {"decision_id": did, "decision": decision, "reason": reason})
    return did
