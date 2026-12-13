"""What customers are told, and when.

Every customer message goes through this outbox. A row may only be sent if it names
the recorded human decision or the pre-approved rule that authorises it (Rule 6).
Each row carries due_at = when the system knew + 15 minutes (Rule 5). The customer
view is built from a whitelist; it never carries other customers, priorities, lines,
downtime or any other internal reason (Rule 8).
"""
from __future__ import annotations

import json
from datetime import timedelta

from common import clock
from engine.adapters import ServiceError, clients
from engine.config import NOTIFY_DEADLINE_MINUTES
from engine.db import db, next_id
from engine.interpret import llm
from engine.promise.holds import audit

CUSTOMER_TEXT = {
    "OFFER": "We can deliver {qty} {unit} of {product} by {date}. This offer is valid until {valid_until}. Reply to accept.",
    "CONFIRMED": "Your order {ref} for {qty} {unit} of {product} is confirmed for delivery by {date}.",
    "UNDER_REVIEW": "A change in our production schedule may affect your order {ref} ({product}, due {date}). "
                    "We are reviewing it now and will confirm the date shortly. Your committed date has not been changed.",
    "DATE_CHANGED": "Your order {ref} for {qty} {unit} of {product} will now be delivered by {date} (previously {previous}). "
                    "We are sorry for the change.",
    "BACK_ON_TRACK": "Update on your order {ref} ({product}): the delivery date of {date} stands.",
}
FEED_STATUS = {"OFFER": "OFFERED", "CONFIRMED": "CONFIRMED", "UNDER_REVIEW": "UNDER_REVIEW", "DATE_CHANGED": "DATE_CHANGED",
               "BACK_ON_TRACK": "CONFIRMED"}


def token_for(factory_id: str, customer_id: str) -> str:
    return f"{factory_id}-{customer_id}".lower()


def build(kind: str, facts: dict) -> tuple[dict, dict]:
    """Customer-safe feed view and email from whitelisted facts only."""
    text = CUSTOMER_TEXT[kind].format(**facts)
    view = {"customer_id": facts["customer_id"], "order_ref": facts["ref"], "product": facts["product"], "qty": facts["qty"],
            "unit": facts["unit"], "committed_date": facts.get("committed_date", facts["date"]), "status": FEED_STATUS[kind],
            "message": text, "as_of": facts["as_of"]}
    return view, {"subject": f"Order {facts['ref']}: {facts['product']}", "body": text}


def enqueue(c, factory_id: str, customer_id: str, commitment_id: str | None, kind: str, dedup_key: str, detected_at: str,
            authorised_by: str | None, view: dict, email: dict) -> str | None:
    if c.execute("SELECT 1 FROM notifications WHERE dedup_key=?", (dedup_key,)).fetchone():
        return None
    nid = next_id(c, "NTF")
    due = (clock.parse(detected_at) + timedelta(minutes=NOTIFY_DEADLINE_MINUTES)).isoformat(timespec="seconds")
    status = "PENDING" if authorised_by else "NEEDS_APPROVAL"
    c.execute("INSERT INTO notifications(id, factory_id, customer_id, commitment_id, kind, dedup_key, detected_at, due_at, authorised_by,"
              " view, email, status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
              (nid, factory_id, customer_id, commitment_id, kind, dedup_key, detected_at, due, authorised_by or "",
               json.dumps(view), json.dumps(email), status))
    if not authorised_by:
        aid = next_id(c, "APR")
        c.execute("INSERT INTO approvals VALUES (?,?,?,?,?,?,?,?,?,?)",
                  (aid, factory_id, "CUSTOMER_MESSAGE", nid, "system", "planner", "PENDING", json.dumps({"notification": nid, "email": email}),
                   clock.now_iso(), None))
    audit(c, factory_id, "system", "NOTIFICATION_QUEUED", nid, {"kind": kind, "authorised_by": authorised_by, "due_at": due})
    return nid


def send_due(factory_id: str | None = None) -> list[str]:
    q = "SELECT * FROM notifications WHERE status='PENDING'" + (" AND factory_id=?" if factory_id else "") + " ORDER BY due_at"
    rows = db.conn().execute(q, (factory_id,) if factory_id else ()).fetchall()
    sent = []
    for r in rows:
        cl = clients(r["factory_id"])
        view, email = json.loads(r["view"]), json.loads(r["email"])
        to = email.get("to") or _contact(cl, r["customer_id"])
        body, source = llm.word({}, "customer", email["body"])
        try:
            cl.mailbox.send({"to": to, "subject": email["subject"], "body": body, "customer_id": r["customer_id"],
                             "thread_id": email.get("thread_id")}, key=r["id"])
            cl.feed.put_order(view)
            with db.tx() as c:
                c.execute("UPDATE notifications SET status='SENT', sent_at=?, attempts=attempts+1 WHERE id=? AND status='PENDING'",
                          (clock.now_iso(), r["id"]))
                audit(c, r["factory_id"], "system", "NOTIFICATION_SENT", r["id"], {"to": to, "wording": source})
            sent.append(r["id"])
        except ServiceError as e:
            with db.tx() as c:
                c.execute("UPDATE notifications SET attempts=attempts+1, last_error=? WHERE id=?", (str(e)[:300], r["id"]))
    return sent


_contacts: dict[tuple, str] = {}


def _contact(cl, customer_id: str) -> str:
    k = (cl.factory_id, customer_id)
    if k not in _contacts:
        for cu in cl.erp.customers():
            _contacts[(cl.factory_id, cu["id"])] = cu.get("contact") or f"{cu['id']}@unknown"
    return _contacts.get(k, f"{customer_id}@unknown")
