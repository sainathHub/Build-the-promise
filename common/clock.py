"""One controllable clock shared by every process.

If var/clock.json exists and holds {"frozen": "<iso datetime>"}, every process
sees that time. Tests and the run log freeze and advance it; otherwise real time.
"""
import json
import os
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
    except (FileNotFoundError, ValueError):
        pass
    return datetime.now(DEFAULT_TZ)


def now_iso() -> str:
    return now().isoformat(timespec="seconds")


def freeze(at: datetime | str) -> None:
    VAR_DIR.mkdir(parents=True, exist_ok=True)
    iso = at if isinstance(at, str) else at.isoformat(timespec="seconds")
    datetime.fromisoformat(iso)  # validate
    tmp = CLOCK_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"frozen": iso}))
    tmp.replace(CLOCK_FILE)


def advance(minutes: float) -> datetime:
    t = now() + timedelta(minutes=minutes)
    freeze(t)
    return t


def unfreeze() -> None:
    CLOCK_FILE.unlink(missing_ok=True)


def parse(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=DEFAULT_TZ)
    return dt
