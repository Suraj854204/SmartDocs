"""SQLite storage. Two tables: invoices and an append-only audit log."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  filename TEXT NOT NULL, mime TEXT NOT NULL, file_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','needs_human','awaiting_second','approved','rejected')),
  ai_data TEXT NOT NULL,      -- exactly what the AI returned, never changed
  data TEXT NOT NULL,         -- current values after clerk corrections
  extract_error TEXT,
  first_approver TEXT,
  version INTEGER NOT NULL DEFAULT 1,
  vendor_key TEXT, number_key TEXT,
  created_at TEXT NOT NULL
);
-- Last line of defence: the database itself refuses a second approval.
CREATE UNIQUE INDEX IF NOT EXISTS one_approval_per_number ON invoices(vendor_key, number_key)
  WHERE status IN ('approved','awaiting_second') AND vendor_key <> '' AND number_key <> '';
CREATE UNIQUE INDEX IF NOT EXISTS one_approval_per_file ON invoices(file_hash)
  WHERE status IN ('approved','awaiting_second');
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  invoice_id INTEGER NOT NULL REFERENCES invoices(id),
  at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL
);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self, write=False):
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            # IMMEDIATE takes the write lock first, so check-then-approve cannot interleave.
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            if conn.in_transaction:
                conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()


def row_to_record(row):
    record = dict(row)
    record["data"] = json.loads(record["data"])
    record["ai_data"] = json.loads(record["ai_data"])
    return record


def all_records(conn):
    return [row_to_record(r) for r in conn.execute("SELECT * FROM invoices ORDER BY id DESC")]


def get_record(conn, invoice_id):
    row = conn.execute("SELECT * FROM invoices WHERE id = ?", (invoice_id,)).fetchone()
    return row_to_record(row) if row else None


def log(conn, invoice_id, actor, action, detail=""):
    conn.execute("INSERT INTO events (invoice_id, at, actor, action, detail) VALUES (?,?,?,?,?)",
                 (invoice_id, now(), actor, action, detail))
