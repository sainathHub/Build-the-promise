"""Working time: shifts, holidays, maintenance, downtime and applied overtime -> minutes per line per day.

Everything here comes from data (calendars, lines, events). No factory is special-cased.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo


def d(s: str) -> date:
    return date.fromisoformat(s[:10])


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


class FactoryCalendar:
    def __init__(self, factory: dict, calendars: list[dict], lines: list[dict],
                 maintenance: list[dict] = (), downtime: list[dict] = (), overtime_applied: list[dict] = ()):
        self.tz = ZoneInfo(factory.get("timezone", "Asia/Kolkata"))
        self.calendars = {c["id"]: c for c in calendars}
        self.lines = {l["id"]: l for l in lines}
        self.dispatch_calendar_id = factory.get("dispatch_calendar_id") or next(iter(self.calendars))
        self.blocks: dict[str, list[tuple[datetime, datetime]]] = {}
        for ev in list(maintenance) + list(downtime):
            self.blocks.setdefault(ev["line_id"], []).append((self._dt(ev["start"]), self._dt(ev["end"])))
        self.overtime: dict[tuple[str, date], float] = {}
        for o in overtime_applied:
            k = (o["line_id"], d(o["day"]))
            self.overtime[k] = self.overtime.get(k, 0) + float(o["minutes"])
        self._cap_cache: dict[tuple[str, date], float] = {}

    def _dt(self, s: str) -> datetime:
        dt = datetime.fromisoformat(s)
        return dt.replace(tzinfo=self.tz) if dt.tzinfo is None else dt

    def local_now(self, now: datetime) -> datetime:
        return now.astimezone(self.tz)

    def cal(self, cal_id: str) -> dict:
        return self.calendars[cal_id]

    def line_cal(self, line_id: str) -> str:
        return self.lines[line_id]["calendar_id"]

    def is_working_day(self, cal_id: str, day: date) -> bool:
        c = self.calendars[cal_id]
        if day.isoformat() in set(c.get("holidays", [])):
            return False
        return any(day.weekday() in s["weekdays"] for s in c["shifts"])

    def shifts(self, line_id: str, day: date) -> list[tuple[datetime, datetime]]:
        c = self.calendars[self.line_cal(line_id)]
        if not self.is_working_day(c["id"], day):
            return []
        out = []
        for s in c["shifts"]:
            if day.weekday() in s["weekdays"]:
                a = datetime.combine(day, _hm(s["start"]), self.tz)
                b = datetime.combine(day, _hm(s["end"]), self.tz)
                if b <= a:
                    b += timedelta(days=1)
                out.append((a, b))
        return out

    def capacity(self, line_id: str, day: date) -> float:
        """Available minutes on a line for a whole day (before any work is loaded)."""
        key = (line_id, day)
        if key in self._cap_cache:
            return self._cap_cache[key]
        if self.lines[line_id].get("status", "ACTIVE") != "ACTIVE":
            return 0.0
        total = 0.0
        for a, b in self.shifts(line_id, day):
            mins = (b - a).total_seconds() / 60
            for x, y in self.blocks.get(line_id, []):
                lo, hi = max(a, x), min(b, y)
                if hi > lo:
                    mins -= (hi - lo).total_seconds() / 60
            total += max(0.0, mins)
        total += self.overtime.get(key, 0.0)
        self._cap_cache[key] = total
        return total

    def remaining_today(self, line_id: str, now: datetime) -> float:
        """Minutes still available today after `now` (ignoring work already loaded)."""
        local = self.local_now(now)
        total = 0.0
        for a, b in self.shifts(line_id, local.date()):
            a = max(a, local)
            if b <= a:
                continue
            mins = (b - a).total_seconds() / 60
            for x, y in self.blocks.get(line_id, []):
                lo, hi = max(a, x), min(b, y)
                if hi > lo:
                    mins -= (hi - lo).total_seconds() / 60
            total += max(0.0, mins)
        return total + self.overtime.get((line_id, local.date()), 0.0)

    def add_working_days(self, day: date, n: int, cal_id: str | None = None) -> date:
        cal_id = cal_id or self.dispatch_calendar_id
        step = 1 if n >= 0 else -1
        while n != 0:
            day += timedelta(days=step)
            if self.is_working_day(cal_id, day):
                n -= step
        return day

    def next_working_day(self, day: date, cal_id: str | None = None, inclusive: bool = True) -> date:
        cal_id = cal_id or self.dispatch_calendar_id
        if not inclusive:
            day += timedelta(days=1)
        while not self.is_working_day(cal_id, day):
            day += timedelta(days=1)
        return day

    def working_days_between(self, a: date, b: date, cal_id: str | None = None) -> int:
        """Working days in (a, b] if b > a; negative count of (b, a] if b < a. Used for slack and delay."""
        cal_id = cal_id or self.dispatch_calendar_id
        if a == b:
            return 0
        lo, hi, sign = (a, b, 1) if b > a else (b, a, -1)
        n, cur = 0, lo
        while cur < hi:
            cur += timedelta(days=1)
            if self.is_working_day(cal_id, cur):
                n += 1
        return sign * n
