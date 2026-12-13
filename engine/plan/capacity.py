"""Line load and free capacity, in minutes per line per day.

Work orders carry the minutes they planned for each day ("segments"). When a day
loses capacity (downtime, a late job, an inserted order), the work that no longer
fits carries forward, ahead of the next day's own work: the queue slips in order.
That is what "do nothing" means. Other modes re-place work by a priority order.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date

from engine.plan.calendar import d
from engine.plan.model import FactoryModel


def _segments_by_day(wos: list[dict], today: date):
    by_day: dict[date, list[list]] = defaultdict(list)
    for w in sorted(wos, key=lambda w: (w.get("sequence") or w["planned_start"] or "", w["id"])):
        for s in w["segments"]:
            day = d(s["day"])
            if day < today:
                continue  # earlier days are done
            by_day[day].append([w["id"], float(s["minutes"])])
    return by_day


def reflow_line(m: FactoryModel, line_id: str, wos: list[dict], priority: list[str] | None = None,
                from_day: date | None = None, earliest: dict[str, date] | None = None,
                capacity_override: dict[date, float] | None = None) -> dict:
    """Returns {placements: {wo: [(day, minutes)]}, remaining: {day: minutes}, finish: {wo: day|None}}."""
    cap = {day: (capacity_override or {}).get(day, m.cal.capacity(line_id, day)) for day in m.days()}
    remaining = dict(cap)
    placements: dict[str, list] = defaultdict(list)
    by_day = _segments_by_day(wos, m.today)
    from_day = from_day if priority is not None else None
    carry: list[list] = []
    pool: dict[str, float] = defaultdict(float)
    for day in m.days():
        if from_day is not None and day >= from_day:
            for wid, mins in carry:
                pool[wid] += mins
            carry = []
            for wid, mins in by_day.get(day, []):
                pool[wid] += mins
            continue
        items = carry + by_day.get(day, [])
        new_carry: list[list] = []
        for wid, mins in items:
            take = min(mins, remaining[day])
            if take > 1e-6:
                placements[wid].append((day, take))
                remaining[day] -= take
            if mins - take > 1e-6:
                if new_carry and new_carry[-1][0] == wid:
                    new_carry[-1][1] += mins - take
                else:
                    new_carry.append([wid, mins - take])
        carry = new_carry
    unplaced = {wid: mins for wid, mins in carry}
    if from_day is not None:
        order = [w for w in priority if w in pool] + [w for w in pool if w not in priority]
        for wid in order:
            left = pool[wid]
            start = max(from_day, (earliest or {}).get(wid, from_day))
            for day in m.days(start):
                if left <= 1e-6:
                    break
                take = min(left, remaining[day])
                if take > 1e-6:
                    placements[wid].append((day, take))
                    remaining[day] -= take
                    left -= take
            if left > 1e-6:
                unplaced[wid] = left
    finish = {}
    for w in wos:
        p = placements.get(w["id"])
        finish[w["id"]] = None if w["id"] in unplaced else (max(x for x, _ in p) if p else None)
    return {"placements": dict(placements), "remaining": remaining, "finish": finish, "unplaced": unplaced, "capacity": cap}


def wos_on(m: FactoryModel, line_id: str, wos: list[dict] | None = None) -> list[dict]:
    return [w for w in (wos if wos is not None else m.work_orders) if w["line_id"] == line_id]


def line_states(m: FactoryModel, held: dict[str, dict[date, float]], wos: list[dict] | None = None) -> dict:
    """Free minutes per line per day for new work: capacity - work orders (re-flowed) - active holds."""
    out = {}
    for line_id in m.lines:
        rf = reflow_line(m, line_id, wos_on(m, line_id, wos))
        free = {}
        for day, rem in rf["remaining"].items():
            f = rem - held.get(line_id, {}).get(day, 0.0)
            if day == m.today:
                f = min(f, m.cal.remaining_today(line_id, m.now) - (rf["capacity"][day] - rem))
            free[day] = max(0.0, f)
        out[line_id] = {"free": free, "finish": rf["finish"], "reflow": rf}
    return out
