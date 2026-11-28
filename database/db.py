"""SQLite access. The only module that writes SQL.

Autocommit connections (isolation_level=None); multi-statement writes use `tx()` (BEGIN IMMEDIATE ... COMMIT).
All SQL uses `?` parameters. Timestamps are UTC ISO-8601 with a trailing Z.
"""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from services.seed_data import SEED_ROWS

SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  file_hash TEXT,
  vendor_name TEXT, vendor_tax_id TEXT, invoice_number TEXT,
  invoice_date TEXT,
  total_amount TEXT,
  currency TEXT,
  status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','paid')),
  verdict TEXT CHECK (verdict IN ('RED','AMBER','GREEN')),
  initial_verdict TEXT CHECK (initial_verdict IN ('RED','AMBER','GREEN')),
  initial_issue_ids_json TEXT,
  model_used TEXT,
  raw_ai_json TEXT,
  final_values_json TEXT,
  edit_diff_json TEXT,
  validation_snapshot_json TEXT,
  override_note TEXT, reject_reason TEXT, reviewer_name TEXT,
  source_kind TEXT, fallback INTEGER NOT NULL DEFAULT 0, fallback_reason TEXT,
  replayed INTEGER NOT NULL DEFAULT 0, as_of TEXT, recorded_label TEXT,
  candidates_json TEXT, doc_text TEXT, page_count INTEGER,
  created_at TEXT NOT NULL, approved_at TEXT,
  file_path TEXT, preview_paths TEXT
);
CREATE INDEX IF NOT EXISTS ix_inv_session ON invoices(session_id);
CREATE TABLE IF NOT EXISTS extraction_cache (
  file_hash TEXT NOT NULL, engine_id TEXT NOT NULL, json TEXT NOT NULL, created_at TEXT NOT NULL,
  PRIMARY KEY (file_hash, engine_id));
CREATE TABLE IF NOT EXISTS daily_usage (day TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS session_usage (session_id TEXT PRIMARY KEY, count INTEGER NOT NULL DEFAULT 0);
"""

INSERT_COLUMNS = (
    "id", "session_id", "file_hash", "vendor_name", "vendor_tax_id", "invoice_number", "invoice_date",
    "total_amount", "currency", "status", "verdict", "initial_verdict", "initial_issue_ids_json", "model_used",
    "raw_ai_json", "final_values_json", "validation_snapshot_json", "source_kind", "fallback", "fallback_reason",
    "replayed", "as_of", "recorded_label", "candidates_json", "doc_text", "page_count", "created_at", "file_path",
    "preview_paths")
LEDGER_COLUMNS = ("vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "total_amount", "currency")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, isolation_level=None, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def tx(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def init_db(path: str) -> None:
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        seed(conn)
    finally:
        conn.close()


def seed(conn: sqlite3.Connection) -> None:
    """Replace the global read-only 'already paid' rows on every boot."""
    with tx(conn):
        conn.execute("DELETE FROM invoices WHERE session_id = 'SEED'")
        for r in SEED_ROWS:
            conn.execute(
                "INSERT INTO invoices (id, session_id, file_hash, vendor_name, vendor_tax_id, invoice_number, "
                "invoice_date, total_amount, currency, status, verdict, model_used, source_kind, created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (r["id"], "SEED", r["file_hash"], r["vendor_name"], r["vendor_tax_id"], r["invoice_number"],
                 r["invoice_date"], r["total_amount"], r["currency"], "paid", "GREEN",
                 "seed (synthetic)", "seed", now_iso()))


# ------------------------------------------------------------------ invoices

def insert_invoice(conn: sqlite3.Connection, row: Dict[str, Any]) -> None:
    cols = [c for c in INSERT_COLUMNS if c in row]
    conn.execute(f"INSERT INTO invoices ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                 [row[c] for c in cols])


def get_invoice(conn: sqlite3.Connection, invoice_id: str, session_id: str) -> Optional[Dict[str, Any]]:
    """Only the visitor's own rows. SEED rows are never returned (read-only, no route reaches them)."""
    if session_id == "SEED":
        return None
    r = conn.execute("SELECT * FROM invoices WHERE id = ? AND session_id = ?", (invoice_id, session_id)).fetchone()
    return dict(r) if r else None


def update_working(conn: sqlite3.Connection, invoice_id: str, *, values_json: str, verdict: str,
                   snapshot_json: str, ledger: Dict[str, Optional[str]]) -> None:
    conn.execute(
        "UPDATE invoices SET final_values_json = ?, verdict = ?, validation_snapshot_json = ?, vendor_name = ?, "
        "vendor_tax_id = ?, invoice_number = ?, invoice_date = ?, total_amount = ?, currency = ? WHERE id = ?",
        (values_json, verdict, snapshot_json, *[ledger.get(c) for c in LEDGER_COLUMNS], invoice_id))


def ledger_rows(conn: sqlite3.Connection, session_id: str) -> List[Dict[str, Any]]:
    """SEED plus this visitor's rows, nothing else."""
    rows = conn.execute(
        "SELECT id, session_id, vendor_name, vendor_tax_id, invoice_number, invoice_date, total_amount, file_hash, "
        "status FROM invoices WHERE session_id IN ('SEED', ?)", (session_id,)).fetchall()
    return [dict(r) for r in rows]


def list_invoices(conn: sqlite3.Connection, session_id: str) -> Tuple[List[dict], List[dict]]:
    cols = ("id, vendor_name, invoice_number, invoice_date, total_amount, currency, status, verdict, "
            "initial_verdict, created_at")
    mine = conn.execute(f"SELECT {cols} FROM invoices WHERE session_id = ? ORDER BY created_at DESC, rowid DESC",
                        (session_id,)).fetchall()
    seeded = conn.execute(f"SELECT {cols} FROM invoices WHERE session_id = 'SEED' ORDER BY rowid").fetchall()
    return [dict(r) for r in mine], [dict(r) for r in seeded]


def approve(conn: sqlite3.Connection, invoice_id: str, session_id: str, *, reviewer_name: str,
            override_note: Optional[str], edit_diff_json: str, snapshot_json: str, values_json: str,
            verdict: str) -> Optional[str]:
    """Returns approved_at, or None when the row is not pending (caller answers 409 NOT_PENDING)."""
    at = now_iso()
    with tx(conn):
        r = conn.execute("SELECT status FROM invoices WHERE id = ? AND session_id = ?",
                         (invoice_id, session_id)).fetchone()
        if not r or r["status"] != "pending":
            return None
        conn.execute(
            "UPDATE invoices SET status = 'approved', approved_at = ?, reviewer_name = ?, override_note = ?, "
            "edit_diff_json = ?, validation_snapshot_json = ?, final_values_json = ?, verdict = ? WHERE id = ?",
            (at, reviewer_name, override_note, edit_diff_json, snapshot_json, values_json, verdict, invoice_id))
    return at


def reject(conn: sqlite3.Connection, invoice_id: str, session_id: str, *, reviewer_name: Optional[str],
           reason: Optional[str]) -> bool:
    with tx(conn):
        r = conn.execute("SELECT status FROM invoices WHERE id = ? AND session_id = ?",
                         (invoice_id, session_id)).fetchone()
        if not r or r["status"] != "pending":
            return False
        conn.execute("UPDATE invoices SET status = 'rejected', reviewer_name = ?, reject_reason = ? WHERE id = ?",
                     (reviewer_name, reason, invoice_id))
    return True


def delete_session(conn: sqlite3.Connection, session_id: str) -> Tuple[int, List[str]]:
    """Delete only this visitor's rows. Returns (row count, stored file names to remove)."""
    if session_id == "SEED":
        return 0, []
    files: List[str] = []
    with tx(conn):
        for r in conn.execute("SELECT file_path, preview_paths FROM invoices WHERE session_id = ?",
                              (session_id,)).fetchall():
            if r["file_path"]:
                files.append(r["file_path"])
            files.extend(json.loads(r["preview_paths"] or "[]"))
        n = conn.execute("DELETE FROM invoices WHERE session_id = ?", (session_id,)).rowcount
        conn.execute("DELETE FROM session_usage WHERE session_id = ?", (session_id,))
    return n, files


# ------------------------------------------------------------------ cache and usage

def cache_get(conn: sqlite3.Connection, file_hash: str, engine_id: str) -> Optional[dict]:
    r = conn.execute("SELECT json FROM extraction_cache WHERE file_hash = ? AND engine_id = ?",
                     (file_hash, engine_id)).fetchone()
    return json.loads(r["json"]) if r else None


def cache_put(conn: sqlite3.Connection, file_hash: str, engine_id: str, raw: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO extraction_cache (file_hash, engine_id, json, created_at) VALUES (?,?,?,?)",
                 (file_hash, engine_id, json.dumps(raw), now_iso()))


def usage_try_consume(conn: sqlite3.Connection, day: str, session_id: str, daily_cap: int, session_cap: int) -> bool:
    """Gemini engine only. Increments both counters only if both are below their cap."""
    with tx(conn):
        d = conn.execute("SELECT count FROM daily_usage WHERE day = ?", (day,)).fetchone()
        s = conn.execute("SELECT count FROM session_usage WHERE session_id = ?", (session_id,)).fetchone()
        if (d["count"] if d else 0) >= daily_cap or (s["count"] if s else 0) >= session_cap:
            return False
        conn.execute("INSERT INTO daily_usage (day, count) VALUES (?, 1) "
                     "ON CONFLICT(day) DO UPDATE SET count = count + 1", (day,))
        conn.execute("INSERT INTO session_usage (session_id, count) VALUES (?, 1) "
                     "ON CONFLICT(session_id) DO UPDATE SET count = count + 1", (session_id,))
    return True
