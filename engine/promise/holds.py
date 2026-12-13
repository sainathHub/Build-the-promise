"""Holds: capacity and stock this system has offered but nobody has accepted yet.

A hold counts against availability only while status is PROVISIONAL or OFFERED and
expires_at is in the future. Expiry is checked at read time, so an expired hold frees
its capacity the moment it expires, whether or not the sweeper has run.
"""
from __future__ import annotations

import json
from collections import defaultdict
from datetime import date

from common import clock
from engine.db import db

ACTIVE = ("PROVISIONAL", "OFFERED")


def active_holds(c, factory_id: str, now_iso: str, exclude_enquiry: str | None = None) -> list[dict]:
    rows = c.execute(
        f"SELECT * FROM holds WHERE factory_id=? AND status IN ({','.join('?' * len(ACTIVE))}) AND expires_at > ?",
        (factory_id, *ACTIVE, now_iso)).fetchall()
    out = []
    for r in rows:
        if exclude_enquiry and r["enquiry_id"] == exclude_enquiry:
            continue
        h = dict(r)
        h["capacity"] = [dict(x) for x in c.execute("SELECT line_id, day, minutes FROM hold_capacity WHERE hold_id=?", (r["id"],))]
        h["material"] = [dict(x) for x in c.execute("SELECT item_id, qty FROM hold_material WHERE hold_id=?", (r["id"],))]
        out.append(h)
    return out


def aggregate(holds: list[dict]) -> tuple[dict, dict]:
    cap: dict[str, dict[date, float]] = defaultdict(lambda: defaultdict(float))
    mat: dict[str, float] = defaultdict(float)
    for h in holds:
        for x in h["capacity"]:
            cap[x["line_id"]][date.fromisoformat(x["day"])] += x["minutes"]
        for x in h["material"]:
            mat[x["item_id"]] += x["qty"]
    return {k: dict(v) for k, v in cap.items()}, dict(mat)


def insert_hold(c, hold_id: str, factory_id: str, enquiry_id: str, answer_id: str, customer_id: str | None,
                item_id: str, qty: float, promised_date: str, expires_at: str, plan: dict) -> None:
    now = clock.now_iso()
    c.execute("INSERT INTO holds(id, factory_id, enquiry_id, answer_id, customer_id, item_id, qty, promised_date, status,"
              " expires_at, created_at, updated_at, plan) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
              (hold_id, factory_id, enquiry_id, answer_id, customer_id, item_id, qty, promised_date, "PROVISIONAL",
               expires_at, now, now, json.dumps(plan)))
    for op in plan["operations"]:
        for cl in op["claims"]:
            c.execute("INSERT INTO hold_capacity(hold_id, line_id, day, minutes) VALUES (?,?,?,?)",
                      (hold_id, op["line_id"], cl["day"], cl["minutes"]))
    for mt in plan["material"]:
        if mt.get("qty"):
            c.execute("INSERT INTO hold_material(hold_id, item_id, qty) VALUES (?,?,?)", (hold_id, mt["item_id"], mt["qty"]))


def release_for_enquiry(c, enquiry_id: str, reason: str) -> list[str]:
    rows = c.execute(f"SELECT id FROM holds WHERE enquiry_id=? AND status IN ({','.join('?' * len(ACTIVE))})",
                     (enquiry_id, *ACTIVE)).fetchall()
    for r in rows:
        set_status(c, r["id"], "RELEASED", reason)
    return [r["id"] for r in rows]


def set_status(c, hold_id: str, status: str, note: str = "", **fields) -> None:
    sets = ", ".join([f"{k}=?" for k in fields])
    c.execute(f"UPDATE holds SET status=?, updated_at=?{', ' + sets if sets else ''} WHERE id=?",
              (status, clock.now_iso(), *fields.values(), hold_id))
    audit(c, None, "system", f"HOLD_{status}", hold_id, {"note": note, **fields})


def expire_due(factory_id: str | None = None) -> list[str]:
    """Mark lapsed holds EXPIRED (bookkeeping only: they already stopped counting)."""
    now = clock.now_iso()
    with db.tx() as c:
        q = f"SELECT id FROM holds WHERE status IN ({','.join('?' * len(ACTIVE))}) AND expires_at <= ?"
        args = [*ACTIVE, now]
        if factory_id:
            q += " AND factory_id=?"
            args.append(factory_id)
        ids = [r["id"] for r in c.execute(q, args).fetchall()]
        for hid in ids:
            set_status(c, hid, "EXPIRED", "offer not accepted in time")
    return ids


def get(hold_id: str) -> dict | None:
    r = db.conn().execute("SELECT * FROM holds WHERE id=?", (hold_id,)).fetchone()
    if not r:
        return None
    h = dict(r)
    h["plan"] = json.loads(h["plan"])
    h["flags"] = json.loads(h["flags"])
    h["is_active"] = h["status"] in ACTIVE and h["expires_at"] > clock.now_iso()
    return h


def audit(c, factory_id, actor, action, subject, payload) -> None:
    c.execute("INSERT INTO audit(at, factory_id, actor, action, subject, payload) VALUES (?,?,?,?,?,?)",
              (clock.now_iso(), factory_id, actor, action, subject, json.dumps(payload, default=str)))
