"""Staff-facing wording of an answer, from the structured result only."""
from engine.interpret import llm


def answer_text(res: dict, request: dict) -> str:
    rq = res["requested"]
    if res["status"] == "CANNOT_PROMISE":
        return f"Cannot promise {rq['qty']:g} {rq['unit']} of {res['item_name']}: {res.get('reason')}."
    lk = res["likelihood"]
    head = (f"Yes: {rq['qty']:g} {rq['unit']} of {res['item_name']} by {rq['date']}." if res.get("can_meet_requested_date")
            else (f"Not by {rq['date']}. {res['qty_by_requested_date']:g} {rq['unit']} can be delivered by {rq['date']}; "
                  f"the full {rq['qty']:g} by {res['earliest_full_delivery']}." if rq.get("date")
                  else f"Earliest delivery for {rq['qty']:g} {rq['unit']} of {res['item_name']}: {res['earliest_full_delivery']}."))
    lines = [head,
             f"Offer: {res['offer']['qty']:g} {res['offer']['unit']} by {res['offer']['delivery_date']}, likelihood {lk['offered_date']:.0%} "
             f"(earliest date {res['earliest_full_delivery']} alone: {lk['earliest_date']:.0%}).",
             "Basis:"] + [f"- {b}" for b in res["basis"]] + ["What would change it:"] + [f"- {w}" for w in res["what_would_change_it"]]
    if res.get("price_of_yes"):
        lines += ["Price of yes:"] + [f"- {p}" for p in res["price_of_yes"]]
    ppc = res.get("previous_promise_check")
    if ppc:
        who = ppc["claim"].get("person") or "Someone"
        lines.append(f"Earlier promise claimed: {who} said {ppc['claim']['date']}. {ppc['note']}")
    if res.get("hold"):
        lines.append(f"Held for this enquiry as {res['hold']['id']} until {res['hold']['expires_at'][:16].replace('T', ' ')}.")
    return "\n".join(lines)


def render(res: dict, request: dict) -> tuple[str, str]:
    t = answer_text(res, request)
    return llm.word(res, "sales representative", t)
