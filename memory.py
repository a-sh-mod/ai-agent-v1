import sqlite3
import os
from datetime import timedelta
from datetime import datetime, timezone
from zoneinfo import ZoneInfo


DB_PATH = "agent.db"
DB_PATH = os.environ.get("DB_PATH", "agent.db")

TZ = ZoneInfo("Australia/Sydney")  # used for "today" boundaries


def _conn():
    return sqlite3.connect(DB_PATH)


def today_str() -> str:
    """Return today's date in ISO format (YYYY-MM-DD) in Sydney timezone."""
    return datetime.now(TZ).date().isoformat()


def tomorrow_str() -> str:
    return (datetime.now(TZ).date() + timedelta(days=1)).isoformat()

def display_date(iso_yyyy_mm_dd: str) -> str:
    """Convert YYYY-MM-DD -> DD-MM-YYYY for UI display only."""
    y, m, d = iso_yyyy_mm_dd.split("-")
    return f"{d}-{m}-{y}"


def _add_column_if_missing(conn: sqlite3.Connection, table: str, col: str, col_def: str) -> None:
    cur = conn.cursor()
    cur.execute(f"PRAGMA table_info({table})")
    cols = {row[1] for row in cur.fetchall()}
    if col not in cols:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def}")
        conn.commit()


def init_db():
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute("""
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            notes TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            done_at TEXT
        )
        """)
        conn.commit()

        # Add scheduled_for safely for existing DBs
        _add_column_if_missing(conn, "tasks", "scheduled_for", "TEXT")


# ---------- Task operations ----------

def add_task(title: str, notes: str = "", scheduled_for: str | None = None) -> int:
    """
    Add a task. scheduled_for is stored as YYYY-MM-DD (ISO).
    Defaults to today's date in Sydney timezone.
    """
    now = datetime.now(timezone.utc).isoformat()  # timestamp for audit/history
    sched = scheduled_for or today_str()

    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO tasks (title, notes, status, created_at, scheduled_for)
            VALUES (?, ?, 'open', ?, ?)
            """,
            (title.strip(), notes.strip(), now, sched),
        )
        conn.commit()
        return cur.lastrowid


def list_tasks(status: str = "open"):
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "SELECT id, title, notes FROM tasks WHERE status=? ORDER BY id ASC",
            (status,),
        )
        return cur.fetchall()


def mark_done(task_id: int) -> bool:
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE tasks SET status='done', done_at=? WHERE id=? AND status='open'",
            (now, task_id),
        )
        conn.commit()
        return cur.rowcount == 1


def reschedule_task(task_id: int, scheduled_for: str) -> bool:
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            "UPDATE tasks SET scheduled_for=? WHERE id=? AND status='open'",
            (scheduled_for, task_id),
        )
        conn.commit()
        return cur.rowcount == 1


# ---------- Date-aware views ----------

def list_open_grouped():
    """
    Returns (overdue, today, future) open tasks, grouped by scheduled_for relative to today.
    Each item is (id, title, notes, scheduled_for)
    """
    t = today_str()
    with _conn() as conn:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT id, title, notes, scheduled_for
            FROM tasks
            WHERE status='open' AND scheduled_for < ?
            ORDER BY scheduled_for ASC, id ASC
            """,
            (t,),
        )
        overdue = cur.fetchall()

        cur.execute(
            """
            SELECT id, title, notes, scheduled_for
            FROM tasks
            WHERE status='open' AND scheduled_for = ?
            ORDER BY id ASC
            """,
            (t,),
        )
        today = cur.fetchall()

        cur.execute(
            """
            SELECT id, title, notes, scheduled_for
            FROM tasks
            WHERE status='open' AND scheduled_for > ?
            ORDER BY scheduled_for ASC, id ASC
            """,
            (t,),
        )
        future = cur.fetchall()

    return overdue, today, future


# ---------- Progress / summary ----------

def sydney_day_bounds_utc(date_iso: str):
    """
    Given YYYY-MM-DD (Sydney date), return (start_utc_iso, end_utc_iso)
    so we can accurately filter done_at which is stored in UTC ISO.
    """
    y, m, d = map(int, date_iso.split("-"))
    start_local = datetime(y, m, d, 0, 0, 0, tzinfo=TZ)
    end_local = start_local + timedelta(days=1)
    start_utc = start_local.astimezone(timezone.utc).isoformat()
    end_utc = end_local.astimezone(timezone.utc).isoformat()
    return start_utc, end_utc


def done_on_date(date_iso: str):
    """
    Tasks marked done within Sydney date boundaries.
    Returns (id, title, notes, done_at)
    """
    start_utc, end_utc = sydney_day_bounds_utc(date_iso)
    with _conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT id, title, notes, done_at
            FROM tasks
            WHERE status='done'
              AND done_at >= ?
              AND done_at < ?
            ORDER BY done_at DESC
            """,
            (start_utc, end_utc),
        )
        return cur.fetchall()


def done_today():
    """Done within Sydney 'today'."""
    return done_on_date(today_str())


def list_open_grouped():
    """
    Returns (carry_over, today, future) open tasks grouped by scheduled_for.
    Uses COALESCE to handle NULL scheduled_for (treat as today).
    Each item is (id, title, notes, scheduled_for)
    """
    t = today_str()
    with _conn() as conn:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT id, title, notes, COALESCE(scheduled_for, ?) as scheduled_for
            FROM tasks
            WHERE status='open' AND COALESCE(scheduled_for, ?) < ?
            ORDER BY scheduled_for ASC, id ASC
            """,
            (t, t, t),
        )
        carry_over = cur.fetchall()

        cur.execute(
            """
            SELECT id, title, notes, COALESCE(scheduled_for, ?) as scheduled_for
            FROM tasks
            WHERE status='open' AND COALESCE(scheduled_for, ?) = ?
            ORDER BY id ASC
            """,
            (t, t, t),
        )
        today = cur.fetchall()

        cur.execute(
            """
            SELECT id, title, notes, COALESCE(scheduled_for, ?) as scheduled_for
            FROM tasks
            WHERE status='open' AND COALESCE(scheduled_for, ?) > ?
            ORDER BY scheduled_for ASC, id ASC
            """,
            (t, t, t),
        )
        future = cur.fetchall()

    return carry_over, today, future


def progress_today():
    """
    Returns (done_count, open_count, total).
    Open_count is all open tasks (regardless of scheduled_for).
    """
    done = done_today()
    open_ = list_tasks("open")
    return len(done), len(open_), len(done) + len(open_)
