"""One controllable clock shared by every process.

var/clock.json, if present, holds either {"frozen": "<iso>"} (time stands still: tests, run log) or
{"start": "<iso>", "real_start": <epoch seconds>} (time runs at normal speed from that start: the demo
starts at the seed data's Monday 16:40 whatever day it is run). Without the file: real time.
"""
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

VAR_DIR = Path(os.environ.get("PROMISE_VAR", Path(__file__).resolve().parent.parent / "var"))
CLOCK_FILE = VAR_DIR / "clock.json"
DEFAULT_TZ = timezone(timedelta(hours=5, minutes=30))


def now() -> datetime:
    try:
        data = json.loads(CLOCK_FILE.read_text())
        if data.get("frozen"):
            return datetime.fromisoformat(data["frozen"])
        if data.get("start"):
            return datetime.fromisoformat(data["start"]) + timedelta(seconds=time.time() - data["real_start"])
    except (FileNotFoundError, ValueError):
        pass
    return datetime.now(DEFAULT_TZ)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def _write(data: dict) -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CLOCK_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(CLOCK_FILE)


def _iso(at: datetime | str) -> str:
    iso = at if isinstance(at, str) else at.isoformat(timespec="seconds")
    datetime.fromisoformat(iso)  # validate
    return iso


def freeze(at: datetime | str) -> None:
    _write({"frozen": _iso(at)})


def run_from(at: datetime | str) -> None:
    """Let time run at normal speed starting from `at`."""
    _write({"start": _iso(at), "real_start": time.time()})


def is_running() -> bool:
    try:
        return bool(json.loads(CLOCK_FILE.read_text()).get("start"))
    except (FileNotFoundError, ValueError):
        return False


def advance(minutes: float) -> datetime:
    """Jump forward; a running clock keeps running from the new time."""
    t = now() + timedelta(minutes=minutes)
    (run_from if is_running() else freeze)(t.isoformat(timespec="seconds"))
    return t


def unfreeze() -> None:
    CLOCK_FILE.unlink(missing_ok=True)


def parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=DEFAULT_TZ)
    return dt
