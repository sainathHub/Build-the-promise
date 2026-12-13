"""Engine-owned state: what was asked, what was answered, what is held, what is promised,
who decided what, and what customers were told. Answers are never updated after the
fact except to attach their wording once."""
from common.clock import VAR_DIR
from common.store import Store

SCHEMA = """
CREATE TABLE IF NOT EXISTS factories (
    id TEXT PRIMARY KEY, urls TEXT NOT NULL, registered_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cursors (
    factory_id TEXT NOT NULL, source TEXT NOT NULL, last_seq INTEGER NOT NULL,
    PRIMARY KEY (factory_id, source));
CREATE TABLE IF NOT EXISTS seen_messages (
    factory_id TEXT NOT NULL, message_id TEXT NOT NULL, enquiry_id TEXT, outcome TEXT NOT NULL, seen_at TEXT NOT NULL,
    PRIMARY KEY (factory_id, message_id));
CREATE TABLE IF NOT EXISTS enquiries (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, customer_id TEXT, thread_id TEXT, source TEXT NOT NULL,
    status TEXT NOT NULL, fingerprint TEXT, request TEXT NOT NULL, parse TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS enquiries_fp ON enquiries(factory_id, fingerprint);
CREATE TABLE IF NOT EXISTS enquiry_messages (
    enquiry_id TEXT NOT NULL, message_id TEXT NOT NULL, relation TEXT NOT NULL, linked_at TEXT NOT NULL,
    PRIMARY KEY (enquiry_id, message_id));
CREATE TABLE IF NOT EXISTS answers (
    id TEXT PRIMARY KEY, enquiry_id TEXT, factory_id TEXT NOT NULL, kind TEXT NOT NULL, asked_at TEXT NOT NULL,
    asked_by TEXT, request TEXT NOT NULL, snapshot BLOB NOT NULL, holds_seen TEXT NOT NULL,
    result TEXT NOT NULL, wording TEXT, wording_source TEXT, algorithm_version TEXT NOT NULL, hold_id TEXT);
CREATE TABLE IF NOT EXISTS holds (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, enquiry_id TEXT NOT NULL, answer_id TEXT NOT NULL,
    customer_id TEXT, item_id TEXT NOT NULL, qty REAL NOT NULL, promised_date TEXT NOT NULL,
    status TEXT NOT NULL, expires_at TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    plan TEXT NOT NULL, quotation_id TEXT, commitment_id TEXT, flags TEXT NOT NULL DEFAULT '[]');
CREATE INDEX IF NOT EXISTS holds_active ON holds(factory_id, status, expires_at);
CREATE TABLE IF NOT EXISTS hold_capacity (
    hold_id TEXT NOT NULL, line_id TEXT NOT NULL, day TEXT NOT NULL, minutes REAL NOT NULL);
CREATE TABLE IF NOT EXISTS hold_material (
    hold_id TEXT NOT NULL, item_id TEXT NOT NULL, qty REAL NOT NULL);
CREATE TABLE IF NOT EXISTS commitments (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, customer_id TEXT NOT NULL, sales_order_id TEXT NOT NULL,
    item_id TEXT NOT NULL, qty REAL NOT NULL, unit TEXT NOT NULL, committed_date TEXT NOT NULL,
    status TEXT NOT NULL, source TEXT NOT NULL, hold_id TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    projection TEXT, risk_episode INTEGER NOT NULL DEFAULT 0,
    UNIQUE (factory_id, sales_order_id));
CREATE TABLE IF NOT EXISTS commitment_versions (
    commitment_id TEXT NOT NULL, version INTEGER NOT NULL, committed_date TEXT NOT NULL,
    reason TEXT NOT NULL, decision_id TEXT, recorded_at TEXT NOT NULL, PRIMARY KEY (commitment_id, version));
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, kind TEXT NOT NULL, subject_id TEXT NOT NULL,
    decided_by TEXT NOT NULL, role TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL,
    rule_id TEXT, payload TEXT NOT NULL, decided_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, kind TEXT NOT NULL, subject_id TEXT NOT NULL,
    requested_by TEXT NOT NULL, route_to_role TEXT NOT NULL, status TEXT NOT NULL, payload TEXT NOT NULL,
    created_at TEXT NOT NULL, decision_id TEXT);
CREATE TABLE IF NOT EXISTS impacts (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, status TEXT NOT NULL, trigger_events TEXT NOT NULL,
    detected_at TEXT NOT NULL, report TEXT NOT NULL, snapshot BLOB NOT NULL, decision_id TEXT, superseded_by TEXT);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY, factory_id TEXT NOT NULL, customer_id TEXT NOT NULL, commitment_id TEXT,
    kind TEXT NOT NULL, dedup_key TEXT NOT NULL UNIQUE, detected_at TEXT NOT NULL, due_at TEXT NOT NULL,
    authorised_by TEXT NOT NULL, view TEXT NOT NULL, email TEXT NOT NULL, status TEXT NOT NULL,
    sent_at TEXT, attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, factory_id TEXT, actor TEXT NOT NULL,
    action TEXT NOT NULL, subject TEXT, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""

db = Store(VAR_DIR / "engine.db", SCHEMA)


def next_id(c, prefix: str) -> str:
    c.execute("INSERT INTO counters(name, value) VALUES (?, 1) ON CONFLICT(name) DO UPDATE SET value = value + 1", (prefix,))
    v = c.execute("SELECT value FROM counters WHERE name=?", (prefix,)).fetchone()[0]
    return f"{prefix}-{v:05d}"
