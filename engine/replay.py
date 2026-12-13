"""Explain any answer exactly as it stood when it was given.

The stored result is returned as-is. Verification re-runs the stored algorithm on the
stored snapshot and the holds it saw. 'Known since' lists facts that were already true
at that moment but only reached the system afterwards: they explain why the answer
was wrong without rewriting it.
"""
from __future__ import annotations

import json

from engine.adapters import clients
from engine.db import db
from engine.plan import snapshot as snapmod
from engine.promise.answer import recompute_from_record

KEYS = ["status", "earliest_full_delivery", "qty_by_requested_date", "offer", "likelihood", "can_meet_requested_date"]


def replay(answer_id: str, verify: bool = True, known_since: bool = True) -> dict:
    row = db.conn().execute("SELECT * FROM answers WHERE id=?", (answer_id,)).fetchone()
    if not row:
        raise KeyError(answer_id)
    result = json.loads(row["result"])
    snap = snapmod.unpack(row["snapshot"])
    out = {"answer_id": answer_id, "enquiry_id": row["enquiry_id"], "factory_id": row["factory_id"], "asked_at": row["asked_at"],
           "asked_by": row["asked_by"], "request": json.loads(row["request"]), "algorithm_version": row["algorithm_version"],
           "as_given": {k: result.get(k) for k in KEYS + ["basis", "what_would_change_it", "price_of_yes", "previous_promise_check", "hold"]},
           "wording_as_given": row["wording"], "wording_source": row["wording_source"],
           "inputs": {"snapshot_taken_at": snap["taken_at"], "event_cursors": snap["cursors"],
                      "open_offers_seen": len(json.loads(row["holds_seen"])), "downtime_known": snap["downtime"],
                      "likelihood_history_rows": snap["likelihood"].get("history_rows")}}
    if verify:
        again = recompute_from_record(row)
        diffs = {k: {"stored": result.get(k), "recomputed": again.get(k)} for k in KEYS if json.dumps(result.get(k), default=str) != json.dumps(again.get(k), default=str)}
        out["verification"] = {"recomputed_from_stored_inputs": True, "identical": not diffs, "differences": diffs}
    if known_since:
        cl = clients(row["factory_id"])
        late = []
        for src in ("production", "erp"):
            for e in getattr(cl, src).events(snap["cursors"].get(src, 0))["events"]:
                if e["source"] in ("engine", "import"):
                    continue
                if e["occurred_at"] <= row["asked_at"] or e["type"] in ("DOWNTIME_ADDED",) and e["payload"].get("start", "9") <= row["asked_at"]:
                    late.append({"system": src, "type": e["type"], "occurred_at": e["occurred_at"], "recorded_at": e["recorded_at"], "payload": e["payload"]})
        out["known_since"] = {"facts_true_then_but_recorded_later": late,
                              "note": ("These were already true when the answer was given but the system had not been told yet. "
                                       "The answer above is what the system said with what it knew.") if late else "Nothing recorded since was already true at that time."}
        hold = result.get("hold") or {}
        com = db.conn().execute("SELECT * FROM commitments WHERE hold_id=?", (hold.get("id"),)).fetchone() if hold.get("id") else None
        if com:
            out["what_happened_next"] = {"commitment_id": com["id"], "committed_date_now": com["committed_date"],
                                         "versions": [dict(v) for v in db.conn().execute("SELECT * FROM commitment_versions WHERE commitment_id=? ORDER BY version", (com["id"],))],
                                         "current_projection": json.loads(com["projection"]) if com["projection"] else None}
    return out
