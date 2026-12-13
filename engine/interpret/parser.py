"""Deterministic reading of an enquiry. This is the only source of the fields that
feed a number (product, quantity, unit, requested date). If it cannot settle a field,
it says so and the system asks; it never guesses."""
from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
REQUEST_CUES = r"(by|before|no later than|latest by|not later than|deliver(?:ed|y)?(?: on| by)?|need(?:ed)? (?:on|by)|until|due)"
CLAIM_CUES = r"(confirm|confirmed|promised|said|told|agreed|quoted|committed|possible)"
UNIT_WORDS = {"pcs": "pcs", "pc": "pcs", "pieces": "pcs", "piece": "pcs", "nos": "pcs", "no": "pcs", "units": "pcs", "unit": "pcs",
              "numbers": "pcs", "sets": "set", "set": "set", "kits": "set", "kit": "set"}


def _resolve_dom(day: int, ref: date) -> date | None:
    y, m = ref.year, ref.month
    for _ in range(2):
        try:
            cand = date(y, m, day)
        except ValueError:
            cand = None
        if cand and cand >= ref:
            return cand
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return None


def _year_for(mon: int, day: int, ref: date) -> date | None:
    try:
        cand = date(ref.year, mon, day)
    except ValueError:
        return None
    return cand if cand >= ref - timedelta(days=60) else date(ref.year + 1, mon, day)


def find_dates(text: str, ref: date) -> list[dict]:
    t = text.lower()
    found, taken = [], []

    def add(m, dt):
        if dt and not any(a < m.end() and m.start() < b for a, b in taken):
            taken.append((m.start(), m.end()))
            found.append({"date": dt, "start": m.start(), "end": m.end(), "text": text[m.start():m.end()]})

    for m in re.finditer(r"\b(\d{4})-(\d{2})-(\d{2})\b", t):
        try:
            add(m, date(int(m[1]), int(m[2]), int(m[3])))
        except ValueError:
            pass
    for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{MON}(?:,?\s+(\d{{4}}))?", t):
        mon = MONTHS[m[2][:3]]
        add(m, date(int(m[3]), mon, int(m[1])) if m[3] else _year_for(mon, int(m[1]), ref))
    for m in re.finditer(rf"\b{MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b(?:,?\s+(\d{{4}}))?", t):
        mon = MONTHS[m[1][:3]]
        add(m, date(int(m[3]), mon, int(m[2])) if m[3] else _year_for(mon, int(m[2]), ref))
    for m in re.finditer(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t):
        try:
            y = int(m[3]) + (2000 if m[3] and len(m[3]) == 2 else 0) if m[3] else None
            add(m, date(y, int(m[2]), int(m[1])) if y else _year_for(int(m[2]), int(m[1]), ref))
        except ValueError:
            pass
    for m in re.finditer(r"\b(?:the\s+)?(\d{1,2})(st|nd|rd|th)\b", t):
        add(m, _resolve_dom(int(m[1]), ref))
    for m in re.finditer(r"\b(today|tomorrow)\b", t):
        add(m, ref if m[1] == "today" else ref + timedelta(days=1))
    return sorted(found, key=lambda x: x["start"])


def _sentence_of(text: str, pos: int) -> tuple[int, int]:
    starts = [0] + [m.end() for m in re.finditer(r"[.!?\n]", text) if m.end() <= pos]
    s = starts[-1]
    nxt = re.search(r"[.!?\n]", text[pos:])
    return s, pos + (nxt.start() if nxt else len(text) - pos)


def classify_dates(text: str, dates: list[dict]) -> tuple[list[dict], list[dict]]:
    requested, claims = [], []
    for dt in dates:
        s, e = _sentence_of(text, dt["start"])
        sent = text[s:e]
        before = text[max(s, dt["start"] - 25):dt["start"]].lower()
        if re.search(CLAIM_CUES, sent.lower()) and not re.search(REQUEST_CUES + r"\s*(the\s+)?$", before):
            who = re.search(r"\b([A-Z][a-z]+)\s+(?:\w+\s+)?(?:already\s+)?(?:confirmed|promised|said|told|agreed|quoted|committed)", sent)
            claims.append(dt | {"person": who[1] if who else None, "sentence": sent.strip()})
        elif re.search(r"today|confirm", dt["text"].lower()) and not re.search(REQUEST_CUES, before):
            continue
        else:
            requested.append(dt | {"cue": bool(re.search(REQUEST_CUES + r"\s*(the\s+)?$", before))})
    return requested, claims


def _norm(s: str) -> str:
    s = s.lower()
    s = re.sub(r"(\d)\s+mm\b", r"\1mm", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s.split())


def _norm_with_map(text: str) -> tuple[str, list[int]]:
    """Normalised text plus, for each normalised word, its character start in the original."""
    words, starts = [], []
    for m in re.finditer(r"[A-Za-z0-9]+(?:\s+mm\b)?", text):
        w = _norm(m.group())
        if w:
            words.append(w)
            starts.append((m.start(), m.end()))
    return " ".join(words), starts


STOP = {"the", "of", "a", "an", "set", "for", "and", "with", "mm"}


def match_product(text: str, catalogue: list[dict]) -> dict:
    t = " " + _norm(text) + " "
    norm_text, spans_map = _norm_with_map(text)
    word_starts = [0]
    for w in norm_text.split()[:-1]:
        word_starts.append(word_starts[-1] + len(w) + 1)
    hits = []  # (start, end, length, item, original span)
    for it in catalogue:
        for phrase in [it["name"]] + it.get("aliases", []):
            p = _norm(phrase)
            if not p:
                continue
            for m in re.finditer(rf"(?<![a-z0-9]){re.escape(p)}(?![a-z0-9])", norm_text):
                wi = word_starts.index(m.start()) if m.start() in word_starts else None
                if wi is None:
                    continue
                wj = wi + len(p.split()) - 1
                hits.append((m.start(), m.end(), len(p), it, (spans_map[wi][0], spans_map[wj][1])))
    if hits:
        keep = [h for h in hits if not any(o is not h and o[0] <= h[0] and h[1] <= o[1] and o[2] > h[2] and o[3]["id"] != h[3]["id"] for o in hits)]
        by_item = {}
        for h in keep:
            if h[3]["id"] not in by_item or h[2] > by_item[h[3]["id"]][2]:
                by_item[h[3]["id"]] = h
        disjoint = []
        for h in sorted(by_item.values(), key=lambda h: -h[2]):
            if not any(not (h[1] <= o[0] or o[1] <= h[0]) for o in disjoint):
                disjoint.append(h)
        overlapping_ties = [h for h in by_item.values() if h not in disjoint and any(
            not (h[1] <= o[0] or o[1] <= h[0]) and o[2] == h[2] for o in disjoint)]
        if len(disjoint) > 1:
            return {"status": "MULTIPLE", "candidates": [h[3] for h in disjoint], "spans": [h[4] for h in disjoint]}
        if overlapping_ties:
            return {"status": "AMBIGUOUS", "candidates": [disjoint[0][3]] + [h[3] for h in overlapping_ties]}
        return {"status": "MATCHED", "item": disjoint[0][3], "how": "name or alias", "spans": [disjoint[0][4]]}
    tokens = set(t.split())
    sizes = set(re.findall(r"\b(\d+)mm\b", t)) | set(re.findall(r"\bdn(\d+)\b", t))
    cands = []
    for it in catalogue:
        name_toks = [x for x in _norm(it["name"]).split() if x not in STOP and not x.isdigit()]
        size = re.findall(r"(\d+)mm|dn(\d+)", _norm(it["name"]))
        it_size = next((a or b for a, b in size), None) if size else None
        words = [x for x in name_toks if not re.match(r"^\d+mm$", x)]
        hit = sum(1 for x in words if x in tokens)
        if hit and (not sizes or it_size in sizes) and (it_size is None or it_size in sizes or not sizes):
            cands.append((hit / max(1, len(words)), bool(it_size and it_size in sizes), it))
    if not cands:
        return {"status": "NOT_FOUND"}
    cands.sort(key=lambda x: (x[1], x[0]), reverse=True)
    top = [c for c in cands if (c[1], c[0]) == (cands[0][1], cands[0][0])]
    if len(top) == 1 and cands[0][0] >= 0.99 and (cands[0][1] or not sizes):
        return {"status": "MATCHED", "item": top[0][2], "how": "all name words present", "spans": []}
    return {"status": "AMBIGUOUS", "candidates": [c[2] for c in cands[:5]]}


def find_quantities(text: str, date_spans: list[dict], product_spans: list = ()) -> list[dict]:
    t = text.lower()
    masked = list(t)
    for a, b in [(x["start"], x["end"]) for x in date_spans] + list(product_spans):
        for i in range(a, b):
            masked[i] = " "
    t2 = "".join(masked)
    t2 = re.sub(r"\b\d+\s*mm\b|\bdn\s?\d+\b|\bm\d+\b|\b(19|20)\d{2}\b", lambda m: " " * len(m.group()), t2)
    t2 = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t2)
    out = []
    for m in re.finditer(r"\b(\d{1,7})\b(?:\s*(?:[a-z]+\s+){0,3}?(pcs|pc|pieces|piece|nos|units|unit|numbers|sets|set|kits|kit)\b)?", t2):
        if m.start() > 0 and t2[m.start() - 1] in "#-/":
            continue
        out.append({"qty": int(m[1]), "unit": UNIT_WORDS.get(m[2]) if m[2] else None, "pos": m.start()})
    return out


def parse(text: str, received: date, catalogue: list[dict]) -> dict:
    dates = find_dates(text, received)
    requested, claims = classify_dates(text, dates)
    product = match_product(text, catalogue)
    qtys = find_quantities(text, dates, product.get("spans", []))
    distinct_q = sorted({q["qty"] for q in qtys})
    unit_words = [q["unit"] for q in qtys if q["unit"]]
    req_dates = sorted({r["date"] for r in requested})
    cued = sorted({r["date"] for r in requested if r.get("cue")})
    return {
        "product": product,
        "quantity": distinct_q[0] if len(distinct_q) == 1 else None,
        "quantity_candidates": distinct_q,
        "unit": unit_words[0] if len(set(unit_words)) == 1 else None,
        "requested_date": (cued[0] if len(cued) == 1 else (req_dates[0] if len(req_dates) == 1 else None)),
        "requested_date_candidates": [x.isoformat() for x in req_dates],
        "previous_promise_claim": ({"date": claims[0]["date"].isoformat(), "person": claims[0]["person"],
                                    "text": claims[0]["sentence"]} if claims else None),
    }


def text_hash(customer: str | None, body: str) -> str:
    return hashlib.sha1(f"{customer}|{_norm(body)}".encode()).hexdigest()[:16]


FWD_MARK = re.compile(r"-{2,}\s*forwarded message\s*-{2,}|^begin forwarded message|^fwd?:", re.I | re.M)


def unwrap_forward(message: dict) -> tuple[str, str, bool]:
    """Returns (original_sender, original_body, was_forward)."""
    body = message.get("body", "")
    m = FWD_MARK.search(body)
    if not m and message.get("kind") != "INTERNAL_FORWARD":
        return message["sender"], body, False
    rest = body[m.end():] if m else body
    sender = re.search(r"from:\s*[^\n<]*<?([\w.+-]+@[\w.-]+)>?", rest, re.I)
    parts = re.split(r"\n\s*\n", rest.strip(), maxsplit=1)
    head_is_header = bool(re.search(r"^(from|to|subject|date|sent):", parts[0], re.I | re.M))
    original = parts[1] if head_is_header and len(parts) > 1 else rest
    original = "\n".join(line[1:].lstrip() if line.startswith(">") else line for line in original.splitlines())
    return (sender[1] if sender else message["sender"]), original.strip(), True
