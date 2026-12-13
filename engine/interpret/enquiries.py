"""From a mailbox message (or a rep's question) to one validated enquiry.

Duplicates: the same message id is processed once; the same customer + body, or the
same customer + product + quantity + date, attaches to the existing open enquiry
instead of creating another. That gives one enquiry, one quotation, one hold.
"""
from __future__ import annotations

import json
from datetime import date

from common import clock
from engine.adapters import clients
from engine.db import db, next_id
from engine.interpret import llm, parser
from engine.promise.holds import audit

OPEN_STATUSES = ("NEEDS_CLARIFICATION", "READY", "ANSWERED", "OFFERED")


def validate(req: dict, items: dict, today: date) -> list[dict]:
    """Questions the data cannot settle. Each names who should answer."""
    q = []
    if not req.get("customer_id"):
        q.append({"field": "customer_id", "ask": "rep", "question": "Which customer is this enquiry from? The sender is not a known customer contact."})
    if not req.get("item_id"):
        cands = req.get("product_candidates") or []
        q.append({"field": "item_id", "ask": "customer",
                  "question": ("Which product do you mean: " + ", ".join(cands[:5]) + "?") if cands else
                  "Which product do you need? We could not match it to our catalogue.",
                  "options": cands[:5]})
    if req.get("multiple_products"):
        q.append({"field": "item_id", "ask": "rep", "question": "The message names several products (" + ", ".join(req["multiple_products"]) +
                  "). Split it into one enquiry per product before answering."})
    if not req.get("qty") or float(req["qty"]) <= 0:
        cands = req.get("qty_candidates") or []
        q.append({"field": "qty", "ask": "customer", "question": "How many do you need?" + (f" (we read {', '.join(map(str, cands))})" if cands else "")})
    item = items.get(req.get("item_id") or "")
    if item:
        su = item.get("sales_uom") or {"uom": "pcs", "pieces_per_uom": 1}
        if su["pieces_per_uom"] != 1 and not req.get("unit"):
            n = req.get("qty") or "N"
            q.append({"field": "unit", "ask": "customer", "options": [su["uom"], "pcs"],
                      "question": f"{item['name']} is sold in {su['uom']}s of {su['pieces_per_uom']}. Do you need {n} {su['uom']}s "
                                  f"({n if isinstance(n, str) else n * su['pieces_per_uom']} pieces) or {n} pieces?"})
        if req.get("unit") == "set" and su["pieces_per_uom"] == 1:
            q.append({"field": "unit", "ask": "customer", "options": ["pcs"],
                      "question": f"{item['name']} is sold by the piece. How many pieces is one set for you?"})
    if req.get("requested_date") and date.fromisoformat(req["requested_date"]) < today:
        q.append({"field": "requested_date", "ask": "customer", "question": f"The date {req['requested_date']} is in the past. Which date did you mean?"})
    if req.get("requested_date_candidates") and len(req["requested_date_candidates"]) > 1 and not req.get("requested_date"):
        q.append({"field": "requested_date", "ask": "customer", "question": "Which delivery date do you need: " + ", ".join(req["requested_date_candidates"]) + "?"})
    for d in req.get("llm_disagreements", []):
        q.append({"field": d["field"], "ask": "rep", "question": f"Two readings of the message disagree on {d['field']}: {d['parser']!r} vs {d['llm']!r}. Which is right?",
                  "options": [d["parser"], d["llm"]]})
    return q


def build_request(factory_id: str, text: str, received: date, customer_id: str | None, items: dict) -> tuple[dict, dict]:
    finished = [i for i in items.values() if i["kind"] == "FINISHED"]
    p = parser.parse(text, received, finished)
    prod = p["product"]
    req = {"customer_id": customer_id, "product_text": text[:300],
           "item_id": prod["item"]["id"] if prod["status"] == "MATCHED" else None,
           "product_candidates": [c["name"] for c in prod.get("candidates", [])] if prod["status"] == "AMBIGUOUS" else [],
           "multiple_products": [c["name"] for c in prod.get("candidates", [])] if prod["status"] == "MULTIPLE" else [],
           "qty": p["quantity"], "qty_candidates": p["quantity_candidates"], "unit": p["unit"],
           "requested_date": p["requested_date"].isoformat() if p["requested_date"] else None,
           "requested_date_candidates": p["requested_date_candidates"],
           "previous_promise_claim": p["previous_promise_claim"]}
    item = items.get(req["item_id"] or "")
    if item and not req["unit"] and (item.get("sales_uom") or {}).get("pieces_per_uom", 1) == 1:
        req["unit"] = item["base_uom"]
    second = llm.extract(text, received) if llm.enabled() else None
    if second:
        req["llm_disagreements"] = llm.compare(req, second, finished, received)
    return req, {"parser": {k: (v.isoformat() if isinstance(v, date) else v) for k, v in p.items() if k != "product"} |
                 {"product_status": prod["status"]}, "llm": second}


def fingerprint(req: dict) -> str | None:
    if not (req.get("customer_id") and req.get("item_id") and req.get("qty")):
        return None
    return f"{req['customer_id']}|{req['item_id']}|{req['qty']}|{req.get('unit')}|{req.get('requested_date')}"


def _find_open(c, factory_id: str, fp: str | None, th: str) -> dict | None:
    q = f"SELECT * FROM enquiries WHERE factory_id=? AND status IN ({','.join('?' * len(OPEN_STATUSES))}) AND (fingerprint=? OR json_extract(parse, '$.text_hash')=?) ORDER BY created_at LIMIT 1"
    r = c.execute(q, (factory_id, *OPEN_STATUSES, fp or "-", th)).fetchone()
    return dict(r) if r else None


def ingest_message(factory_id: str, message_id: str) -> dict:
    """Process one mailbox message exactly once."""
    if db.conn().execute("SELECT 1 FROM seen_messages WHERE factory_id=? AND message_id=?", (factory_id, message_id)).fetchone():
        return {"outcome": "ALREADY_SEEN"}
    cl = clients(factory_id)
    msg = cl.mailbox.message(message_id)
    now = clock.now_iso()
    if msg["kind"] == "OUTBOUND":
        with db.tx() as c:
            c.execute("INSERT OR IGNORE INTO seen_messages VALUES (?,?,?,?,?)", (factory_id, message_id, None, "OUTBOUND", now))
        return {"outcome": "OUTBOUND"}
    sender, body, was_fwd = parser.unwrap_forward(msg)
    cust = cl.erp.resolve_customer(sender)
    items = {i["id"]: i for i in cl.erp.items()}
    received = clock.parse(msg["received_at"]).date()
    th = parser.text_hash(cust["id"] if cust else sender, body)
    with db.tx() as c:
        if c.execute("SELECT 1 FROM seen_messages WHERE factory_id=? AND message_id=?", (factory_id, message_id)).fetchone():
            return {"outcome": "ALREADY_SEEN"}
        # a reply in a thread we asked questions on fills in the missing fields
        thread_enq = c.execute("SELECT * FROM enquiries WHERE factory_id=? AND thread_id=? AND status='NEEDS_CLARIFICATION' ORDER BY created_at DESC LIMIT 1",
                               (factory_id, msg["thread_id"])).fetchone()
    req, readings = build_request(factory_id, body, received, cust["id"] if cust else None, items)
    if msg.get("attachments"):
        readings["attachments_not_read"] = [a["filename"] for a in msg["attachments"]]
    with db.tx() as c:
        if c.execute("SELECT 1 FROM seen_messages WHERE factory_id=? AND message_id=?", (factory_id, message_id)).fetchone():
            return {"outcome": "ALREADY_SEEN"}
        if thread_enq and not was_fwd:
            enq = dict(thread_enq)
            merged = json.loads(enq["request"])
            for k in ("item_id", "qty", "unit", "requested_date"):
                if req.get(k) and not merged.get(k):
                    merged[k] = req[k]
            return _store_update(c, factory_id, enq, merged, message_id, "CLARIFICATION_REPLY", items, now)
        fp = fingerprint(req)
        existing = _find_open(c, factory_id, fp, th)
        if existing:
            c.execute("INSERT OR IGNORE INTO enquiry_messages VALUES (?,?,?,?)", (existing["id"], message_id, "FORWARD" if was_fwd else "DUPLICATE", now))
            c.execute("INSERT OR IGNORE INTO seen_messages VALUES (?,?,?,?,?)", (factory_id, message_id, existing["id"], "DUPLICATE", now))
            audit(c, factory_id, "system", "DUPLICATE_LINKED", existing["id"], {"message_id": message_id, "forward": was_fwd})
            return {"outcome": "DUPLICATE", "enquiry_id": existing["id"]}
        eid = next_id(c, "ENQ")
        questions = validate(req, items, received)
        status = "NEEDS_CLARIFICATION" if questions else "READY"
        c.execute("INSERT INTO enquiries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (eid, factory_id, req["customer_id"], msg["thread_id"], "FORWARD" if was_fwd else "EMAIL", status, fp,
                   json.dumps(req), json.dumps(readings | {"text_hash": th, "questions": questions, "sender": sender,
                                                           "subject": msg.get("subject"), "original_body": body}), now, now))
        c.execute("INSERT INTO enquiry_messages VALUES (?,?,?,?)", (eid, message_id, "ORIGINAL", now))
        c.execute("INSERT INTO seen_messages VALUES (?,?,?,?,?)", (factory_id, message_id, eid, "CREATED", now))
        audit(c, factory_id, "system", "ENQUIRY_CREATED", eid, {"message_id": message_id, "status": status, "request": req})
    return {"outcome": "CREATED", "enquiry_id": eid, "status": status}


def _store_update(c, factory_id, enq, merged, message_id, relation, items, now):
    readings = json.loads(enq["parse"])
    questions = validate(merged, items, clock.now().date())
    status = "NEEDS_CLARIFICATION" if questions else "READY"
    readings["questions"] = questions
    c.execute("UPDATE enquiries SET request=?, parse=?, status=?, fingerprint=?, updated_at=? WHERE id=?",
              (json.dumps(merged), json.dumps(readings), status, fingerprint(merged), now, enq["id"]))
    if message_id:
        c.execute("INSERT OR IGNORE INTO enquiry_messages VALUES (?,?,?,?)", (enq["id"], message_id, relation, now))
        c.execute("INSERT OR IGNORE INTO seen_messages VALUES (?,?,?,?,?)", (factory_id, message_id, enq["id"], relation, now))
    audit(c, factory_id, "system", "ENQUIRY_UPDATED", enq["id"], {"relation": relation, "status": status, "request": merged})
    return {"outcome": relation, "enquiry_id": enq["id"], "status": status}


def clarify(enquiry_id: str, fields: dict, actor: str) -> dict:
    """A rep fills in what the message could not settle (after asking the customer if needed)."""
    enq = get(enquiry_id)
    cl = clients(enq["factory_id"])
    items = {i["id"]: i for i in cl.erp.items()}
    merged = enq["request"] | {k: v for k, v in fields.items() if k in ("customer_id", "item_id", "qty", "unit", "requested_date") and v not in (None, "")}
    if "qty" in fields and fields["qty"] not in (None, ""):
        merged["qty"] = float(fields["qty"])
    merged.pop("llm_disagreements", None) if fields.get("resolve_disagreements", True) else None
    merged["multiple_products"] = [] if fields.get("item_id") else merged.get("multiple_products", [])
    if merged.get("item_id") and merged["item_id"] not in items:
        raise ValueError(f"unknown item {merged['item_id']}")
    with db.tx() as c:
        row = dict(c.execute("SELECT * FROM enquiries WHERE id=?", (enquiry_id,)).fetchone())
        out = _store_update(c, enq["factory_id"], row, merged, None, "CLARIFIED", items, clock.now_iso())
        audit(c, enq["factory_id"], actor, "CLARIFIED", enquiry_id, fields)
    return out


def create_from_rep(factory_id: str, fields: dict, actor: str) -> dict:
    """A rep asks directly ('can we promise 250 of X by the 20th?') without an email."""
    cl = clients(factory_id)
    items = {i["id"]: i for i in cl.erp.items()}
    today = clock.now().date()
    if fields.get("text"):
        req, readings = build_request(factory_id, fields["text"], today, fields.get("customer_id"), items)
    else:
        req, readings = {"customer_id": fields.get("customer_id"), "previous_promise_claim": None}, {}
    for k in ("item_id", "qty", "unit", "requested_date"):
        if fields.get(k) not in (None, ""):
            req[k] = float(fields[k]) if k == "qty" else fields[k]
    item = items.get(req.get("item_id") or "")
    if item and not req.get("unit") and (item.get("sales_uom") or {}).get("pieces_per_uom", 1) == 1:
        req["unit"] = item["base_uom"]
    questions = validate(req, items, today)
    now = clock.now_iso()
    with db.tx() as c:
        eid = next_id(c, "ENQ")
        c.execute("INSERT INTO enquiries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (eid, factory_id, req.get("customer_id"), None, "REP", "NEEDS_CLARIFICATION" if questions else "READY",
                   fingerprint(req), json.dumps(req), json.dumps(readings | {"questions": questions, "asked_by": actor}), now, now))
        audit(c, factory_id, actor, "ENQUIRY_CREATED", eid, {"source": "REP", "request": req})
    return {"enquiry_id": eid, "status": "NEEDS_CLARIFICATION" if questions else "READY", "questions": questions}


def get(enquiry_id: str) -> dict:
    r = db.conn().execute("SELECT * FROM enquiries WHERE id=?", (enquiry_id,)).fetchone()
    if not r:
        raise KeyError(enquiry_id)
    e = dict(r)
    e["request"] = json.loads(e["request"])
    e["parse"] = json.loads(e["parse"])
    e["messages"] = [dict(x) for x in db.conn().execute("SELECT * FROM enquiry_messages WHERE enquiry_id=? ORDER BY linked_at", (enquiry_id,))]
    return e
