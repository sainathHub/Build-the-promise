"""SQLite helpers shared by the stand-ins and the engine.

Stand-ins keep their facts as JSON documents keyed by (factory_id, kind, id).
Every change also appends to an ordered event log carrying occurred_at (when it
was true in the factory) and recorded_at (when this system learned it).
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from common import clock

_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    factory_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL,
    data TEXT NOT NULL, recorded_at TEXT NOT NULL,
    PRIMARY KEY (factory_id, kind, id)
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    factory_id TEXT NOT NULL, type TEXT NOT NULL,
    occurred_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
    source TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_factory ON events(factory_id, seq);
CREATE TABLE IF NOT EXISTS idempotency (
    key TEXT PRIMARY KEY, response TEXT NOT NULL, recorded_at TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path, extra_schema: str = ""):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self.conn().executescript(_SCHEMA + extra_schema)

    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, isolation_level=None, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA busy_timeout=30000")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.conn = c
        return c

    @contextmanager
    def tx(self, immediate: bool = True):
        """One write transaction. BEGIN IMMEDIATE takes the write lock up front,
        so concurrent claimers are serialized instead of both reading stale state."""
        c = self.conn()
        c.execute("BEGIN IMMEDIATE" if immediate else "BEGIN")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise

    # ---- document helpers -------------------------------------------------
    def put(self, c, factory_id: str, kind: str, id_: str, data: dict) -> None:
        c.execute(
            "INSERT INTO docs(factory_id, kind, id, data, recorded_at) VALUES (?,?,?,?,?) "
            "ON CONFLICT(factory_id, kind, id) DO UPDATE SET data=excluded.data, recorded_at=excluded.recorded_at",
            (factory_id, kind, id_, json.dumps(data), clock.now_iso()),
        )

    def get(self, factory_id: str, kind: str, id_: str, c=None) -> dict | None:
        c = c or self.conn()
        row = c.execute("SELECT data FROM docs WHERE factory_id=? AND kind=? AND id=?", (factory_id, kind, id_)).fetchone()
        return json.loads(row["data"]) if row else None

    def all(self, factory_id: str, kind: str, c=None) -> list[dict]:
        c = c or self.conn()
        rows = c.execute("SELECT data FROM docs WHERE factory_id=? AND kind=? ORDER BY id", (factory_id, kind)).fetchall()
        return [json.loads(r["data"]) for r in rows]

    def delete(self, c, factory_id: str, kind: str, id_: str) -> None:
        c.execute("DELETE FROM docs WHERE factory_id=? AND kind=? AND id=?", (factory_id, kind, id_))

    def factories(self) -> list[str]:
        return [r[0] for r in self.conn().execute("SELECT DISTINCT factory_id FROM docs").fetchall()]

    # ---- event log --------------------------------------------------------
    def emit(self, c, factory_id: str, type_: str, payload: dict, occurred_at: str | None = None, source: str = "external") -> int:
        rec = clock.now_iso()
        cur = c.execute(
            "INSERT INTO events(factory_id, type, occurred_at, recorded_at, source, payload) VALUES (?,?,?,?,?,?)",
            (factory_id, type_, occurred_at or rec, rec, source, json.dumps(payload)),
        )
        return cur.lastrowid

    def events(self, factory_id: str, after_seq: int = 0, limit: int = 500) -> list[dict]:
        rows = self.conn().execute(
            "SELECT * FROM events WHERE factory_id=? AND seq>? ORDER BY seq LIMIT ?", (factory_id, after_seq, limit)
        ).fetchall()
        return [
            {"seq": r["seq"], "factory_id": r["factory_id"], "type": r["type"], "occurred_at": r["occurred_at"],
             "recorded_at": r["recorded_at"], "source": r["source"], "payload": json.loads(r["payload"])}
            for r in rows
        ]

    def last_seq(self, factory_id: str) -> int:
        row = self.conn().execute("SELECT MAX(seq) FROM events WHERE factory_id=?", (factory_id,)).fetchone()
        return row[0] or 0

    # ---- idempotency ------------------------------------------------------
    def idem_get(self, c, key: str | None) -> dict | None:
        if not key:
            return None
        row = c.execute("SELECT response FROM idempotency WHERE key=?", (key,)).fetchone()
        return json.loads(row["response"]) if row else None

    def idem_put(self, c, key: str | None, response: dict) -> None:
        if key:
            c.execute("INSERT OR REPLACE INTO idempotency(key, response, recorded_at) VALUES (?,?,?)",
                      (key, json.dumps(response), clock.now_iso()))

    def reset(self, factory_id: str | None = None) -> None:
        with self.tx() as c:
            if factory_id:
                c.execute("DELETE FROM docs WHERE factory_id=?", (factory_id,))
                c.execute("DELETE FROM events WHERE factory_id=?", (factory_id,))
            else:
                c.execute("DELETE FROM docs")
                c.execute("DELETE FROM events")
                c.execute("DELETE FROM idempotency")
