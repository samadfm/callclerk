"""SQLite call log (single source of truth). Lives in the ./data volume."""
import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(os.getenv("DB_PATH") or Path(os.getenv("DATA_DIR", "/data")) / "callclerk.db")
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS calls (
  call_id TEXT PRIMARY KEY, created_at TEXT, source TEXT, phone TEXT, target_name TEXT, mode TEXT,
  task TEXT, status TEXT, duration_s INTEGER, end_reason TEXT, transcript TEXT, summary TEXT,
  outcome TEXT, follow_up TEXT, quality INTEGER, live_model TEXT, emailed INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT, call_id TEXT, tip TEXT);
CREATE TABLE IF NOT EXISTS do_not_call (phone TEXT PRIMARY KEY, added_at TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT, actor TEXT, action TEXT, detail TEXT);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


def _conn():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    return c


def init():
    with _lock, _conn() as c:
        c.executescript(SCHEMA)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def insert_call(call_id: str, **f):
    with _lock, _conn() as c:
        c.execute("INSERT INTO calls (call_id, created_at, source, phone, target_name, mode, task, status) "
                  "VALUES (?,?,?,?,?,?,?,?)",
                  (call_id, now(), f.get("source", ""), f.get("phone", ""), f.get("target_name", ""),
                   f.get("mode", ""), f.get("task", ""), f.get("status", "queued")))


def update_call(call_id: str, **f):
    if not f:
        return
    for k in ("transcript",):
        if k in f and not isinstance(f[k], str):
            f[k] = json.dumps(f[k], ensure_ascii=False)
    cols = ", ".join(f"{k}=?" for k in f)
    with _lock, _conn() as c:
        c.execute(f"UPDATE calls SET {cols} WHERE call_id=?", (*f.values(), call_id))


def get_call(call_id: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM calls WHERE call_id=?", (call_id,)).fetchone()
    return dict(r) if r else None


def recent_calls(limit: int = 50) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT call_id, created_at, phone, target_name, mode, status, outcome, duration_s "
                         "FROM calls ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def calls_since(hours: int = 24) -> int:
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat(timespec="seconds")
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM calls WHERE created_at >= ? AND status NOT IN ('dry_run', 'dispatch_failed')",
                         (since,)).fetchone()[0]


def is_blocked(phone: str) -> bool:
    with _conn() as c:
        return c.execute("SELECT 1 FROM do_not_call WHERE phone=?", (phone,)).fetchone() is not None


def block(phone: str, note: str = ""):
    with _lock, _conn() as c:
        c.execute("INSERT OR REPLACE INTO do_not_call VALUES (?,?,?)", (phone, now(), note))


def add_lessons(call_id: str, tips: list[str]):
    with _lock, _conn() as c:
        c.executemany("INSERT INTO lessons (created_at, call_id, tip) VALUES (?,?,?)",
                      [(now(), call_id, t) for t in tips])


def recent_lessons(limit: int = 12) -> str:
    with _conn() as c:
        rows = c.execute("SELECT tip FROM lessons ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return "\n".join(r[0] for r in rows)


def purge_older_than(days: int) -> int:
    if days <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    with _lock, _conn() as c:
        cur = c.execute("UPDATE calls SET transcript='', task='' WHERE created_at < ? AND transcript != ''", (cutoff,))
        return cur.rowcount


def audit(actor: str, action: str, detail: str = ""):
    with _lock, _conn() as c:
        c.execute("INSERT INTO audit_log (at, actor, action, detail) VALUES (?,?,?,?)",
                  (now(), actor[:60], action[:60], detail[:300]))


def recent_audit(limit: int = 100) -> list[dict]:
    with _conn() as c:
        return [dict(r) for r in c.execute("SELECT at, actor, action, detail FROM audit_log ORDER BY id DESC LIMIT ?",
                                           (limit,)).fetchall()]


def seconds_since_last_call(phone: str = "") -> float | None:
    q = "SELECT created_at FROM calls WHERE status NOT IN ('dry_run', 'dispatch_failed')" + (" AND phone=?" if phone else "") + \
        " ORDER BY created_at DESC LIMIT 1"
    with _conn() as c:
        r = c.execute(q, (phone,) if phone else ()).fetchone()
    if not r:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(r[0])).total_seconds()


def purge_recordings(days: int, folder: Path) -> int:
    if days <= 0 or not folder.exists():
        return 0
    cutoff = datetime.now(timezone.utc).timestamp() - days * 86400
    n = 0
    for f in folder.glob("*.wav"):
        if f.stat().st_mtime < cutoff:
            f.unlink(missing_ok=True)
            n += 1
    return n
