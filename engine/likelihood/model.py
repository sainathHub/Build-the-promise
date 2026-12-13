"""How likely a date is to hold, computed only from planned-versus-actual history.

For each line, delay = working days between planned and actual completion.
Per-line distributions are shrunk toward the factory-wide distribution with
strength k (policy `likelihood_prior_strength`), so a line with little history
is not trusted blindly. A plan's delay is the sum of its operations' delays
(convolution, assuming independence). P(date holds) = P(total delay <= slack).
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import date

from engine.plan.calendar import FactoryCalendar, d

LO, HI = -3, 12
UNSEEN = 99  # a delay longer than anything in the history
_fit_cache: dict[str, dict] = {}


def delays(history: list[dict], cal: FactoryCalendar) -> list[tuple[str, str, int]]:
    out = []
    for h in history:
        cal_id = cal.line_cal(h["line_id"]) if h["line_id"] in cal.lines else None
        dl = cal.working_days_between(d(h["planned_completion"]), d(h["actual_completion"]), cal_id)
        out.append((h["line_id"], h["planned_completion"], max(LO, min(HI, dl))))
    return out


def _pmf(values: list[int]) -> dict[int, float]:
    c = Counter(values)
    n = len(values) or 1
    return {k: v / n for k, v in sorted(c.items())}


def fit_from_delays(rows: list[tuple[str, str, int]], k: float) -> dict:
    pooled = _pmf([r[2] for r in rows]) if rows else {0: 1.0}
    by_line: dict[str, list[int]] = {}
    for line, _, dl in rows:
        by_line.setdefault(line, []).append(dl)
    lines = {}
    for line, vals in by_line.items():
        own = _pmf(vals)
        n = len(vals)
        keys = sorted(set(own) | set(pooled))
        shrunk = {x: (n * own.get(x, 0) + k * pooled.get(x, 0)) / (n + k) for x in keys}
        tail = 1 / (n + 2)  # rule of succession: history cannot rule out a delay it has never seen
        pmf = {str(x): p * (1 - tail) for x, p in shrunk.items()}
        pmf[str(UNSEEN)] = tail
        lines[line] = {"n": n, "pmf": pmf, "unseen_tail": round(tail, 4),
                       "raw_on_time_rate": round(sum(1 for v in vals if v <= 0) / n, 4)}
    return {"method": "empirical-shrunk-v1", "k": k, "n_total": len(rows),
            "pooled": {str(x): p for x, p in pooled.items()}, "lines": lines}


def fit(history: list[dict], cal: FactoryCalendar, k: float, cache_key: str | None = None) -> dict:
    digest = hashlib.sha1(json.dumps([cache_key, k, len(history), history[-1] if history else None,
                                      sum(len(h["actual_completion"]) for h in history)]).encode()).hexdigest()
    if digest in _fit_cache:
        return _fit_cache[digest]
    table = fit_from_delays(delays(history, cal), k) | {"history_rows": len(history), "digest": digest}
    _fit_cache[digest] = table
    return table


def pmf_for(table: dict, line_id: str) -> dict[int, float]:
    src = table["lines"].get(line_id, {}).get("pmf") or table["pooled"]
    return {int(x): p for x, p in src.items()}


def convolve(a: dict[int, float], b: dict[int, float]) -> dict[int, float]:
    out: dict[int, float] = {}
    for x, p in a.items():
        for y, q in b.items():
            out[x + y] = out.get(x + y, 0) + p * q
    return out


def prob_within(table: dict, lines: list[str], slack: int) -> float:
    """P(sum of delays on these operations' lines <= slack working days)."""
    dist = {0: 1.0}
    for ln in lines:
        dist = convolve(dist, pmf_for(table, ln))
    return round(sum(p for x, p in dist.items() if x <= slack), 3)


def sample_size(table: dict, lines: list[str]) -> dict:
    return {ln: table["lines"].get(ln, {}).get("n", 0) for ln in lines}


def calibration(history: list[dict], cal: FactoryCalendar, k: float, test_fraction: float = 0.25) -> dict:
    """Fit on the earlier history, score on the later part (time split, no leakage).
    Prediction: P(delay <= s) for s in 0..3 per job's line; outcome: did it happen."""
    rows = sorted(delays(history, cal), key=lambda r: r[1])
    cut = int(len(rows) * (1 - test_fraction))
    train, test = rows[:cut], rows[cut:]
    model = fit_from_delays(train, k)
    pooled_rate = {s: sum(1 for r in train if r[2] <= s) / max(1, len(train)) for s in range(4)}
    preds, base, outs = [], [], []
    per_line: dict[str, dict] = {}
    for line, _, dl in test:
        for s in range(4):
            p = prob_within(model, [line], s)
            o = 1 if dl <= s else 0
            preds.append(p), base.append(pooled_rate[s]), outs.append(o)
            if s == 0:
                pl = per_line.setdefault(line, {"jobs": 0, "predicted_on_time": p, "actual_on_time": 0})
                pl["jobs"] += 1
                pl["actual_on_time"] += o
    for pl in per_line.values():
        pl["actual_on_time"] = round(pl["actual_on_time"] / pl["jobs"], 3)
    brier = sum((p - o) ** 2 for p, o in zip(preds, outs)) / max(1, len(outs))
    brier_base = sum((p - o) ** 2 for p, o in zip(base, outs)) / max(1, len(outs))
    bins = []
    for lo in [i / 10 for i in range(10)]:
        idx = [i for i, p in enumerate(preds) if lo <= p < lo + 0.1 or (lo == 0.9 and p == 1.0)]
        if idx:
            bins.append({"bin": f"{lo:.1f}-{lo + 0.1:.1f}", "n": len(idx),
                         "mean_predicted": round(sum(preds[i] for i in idx) / len(idx), 3),
                         "observed_rate": round(sum(outs[i] for i in idx) / len(idx), 3)})
    return {"method": "empirical-shrunk-v1", "k": k, "train_jobs": len(train), "test_jobs": len(test),
            "train_period": [train[0][1], train[-1][1]] if train else None,
            "test_period": [test[0][1], test[-1][1]] if test else None,
            "brier_score": round(brier, 4), "brier_baseline_constant_rate": round(brier_base, 4),
            "per_line_slack0": per_line, "reliability": bins}
