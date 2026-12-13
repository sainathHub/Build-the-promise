"""The language model is optional and never the source of a number.

Allowed: a second reading of an enquiry (disagreement becomes a question for the rep),
and wording of explanations and customer messages from structured facts.
Not allowed: producing a date, quantity or likelihood that the system uses.
Switch: LLM_ENABLED=false (default). Any error or refusal falls back to templates.
"""
from __future__ import annotations

import re
from datetime import date

from pydantic import BaseModel

from engine import config


def enabled() -> bool:
    return config.llm_enabled()


class Extraction(BaseModel):
    product_mention: str | None
    quantity: float | None
    unit: str | None
    requested_date: str | None
    previously_promised_date: str | None


_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic
        _client = anthropic.Anthropic()
    return _client


def extract(text: str, received: date) -> dict | None:
    try:
        resp = _get_client().messages.parse(
            model=config.LLM_MODEL, max_tokens=2000,
            system="Extract what a customer enquiry to a factory asks for. Use null for anything not stated. "
                   "Dates as YYYY-MM-DD. A date someone says was confirmed earlier is previously_promised_date, not requested_date.",
            messages=[{"role": "user", "content": f"Message received on {received.isoformat()}:\n\n{text}"}],
            output_format=Extraction)
        if resp.stop_reason == "refusal" or resp.parsed_output is None:
            return None
        return resp.parsed_output.model_dump()
    except Exception:
        return None


def compare(req: dict, second: dict, finished: list[dict], received: date) -> list[dict]:
    from engine.interpret.parser import match_product
    out = []
    if second.get("product_mention"):
        m = match_product(second["product_mention"], finished)
        llm_item = m["item"]["id"] if m["status"] == "MATCHED" else None
        if llm_item and req.get("item_id") and llm_item != req["item_id"]:
            out.append({"field": "item_id", "parser": req["item_id"], "llm": llm_item})
    if second.get("quantity") and req.get("qty") and float(second["quantity"]) != float(req["qty"]):
        out.append({"field": "qty", "parser": req["qty"], "llm": second["quantity"]})
    if second.get("requested_date") and req.get("requested_date") and second["requested_date"] != req["requested_date"]:
        out.append({"field": "requested_date", "parser": req["requested_date"], "llm": second["requested_date"]})
    return out


def word(facts: dict, audience: str, template_text: str) -> tuple[str, str]:
    """Rewrite template_text more naturally. Every number in the output must already be in the
    template; otherwise the template is used. Returns (text, source)."""
    if not enabled():
        return template_text, "template"
    try:
        resp = _get_client().messages.create(
            model=config.LLM_MODEL, max_tokens=1500,
            system=("Rewrite the factory message below so it reads naturally for a " + audience + ". "
                    "Keep every date, quantity and percentage exactly as written. Add no new facts, numbers, names or reasons."),
            messages=[{"role": "user", "content": template_text}])
        if resp.stop_reason == "refusal":
            return template_text, "template"
        text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
        nums = lambda s: set(re.findall(r"\d+(?:[.,:-]\d+)*", s))
        if not text or not nums(text) <= nums(template_text):
            return template_text, "template (model output rejected: changed a number)"
        return text, f"llm:{config.LLM_MODEL}"
    except Exception as e:
        return template_text, f"template (model unavailable: {type(e).__name__})"


# ---- offline stand-in for the model (tests and run log; makes no network call) ----------
class _Resp:
    def __init__(self, text=None, parsed=None, stop="end_turn"):
        from types import SimpleNamespace
        self.content = [SimpleNamespace(type="text", text=text or "")]
        self.parsed_output, self.stop_reason = parsed, stop


class FakeClient:
    """mode 'agreeable': rewrites politely, keeps every number; reads nothing it disagrees with.
    mode 'adversarial': rewrites with every number nudged and reads the quantity as 999.
    mode 'refusing': refuses everything. Used to prove the numbers never come from the model."""

    def __init__(self, mode: str):
        self.mode = mode
        self.messages = self

    def parse(self, **kw):
        if self.mode == "refusing":
            return _Resp(stop="refusal")
        q = 999.0 if self.mode == "adversarial" else None
        return _Resp(parsed=Extraction(product_mention=None, quantity=q, unit=None, requested_date=None, previously_promised_date=None))

    def create(self, **kw):
        if self.mode == "refusing":
            return _Resp(stop="refusal")
        text = kw["messages"][0]["content"]
        if self.mode == "adversarial":
            text = re.sub(r"\d+", lambda m: str(int(m.group()) + 1), text)
        return _Resp(text="Here is where things stand.\n" + text)


def use_fake(mode: str | None) -> None:
    global _client
    _client = FakeClient(mode) if mode else None
