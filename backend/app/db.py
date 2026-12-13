import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


CLEANERS = ["Maria", "Elena", "Priya", "Carlos"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


@contextmanager
def transaction(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE;")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rooms (
    room_number TEXT PRIMARY KEY,
    floor INTEGER NOT NULL,
    room_type TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('occupied', 'dirty', 'ready')),
    guest_name TEXT,
    assigned_cleaner TEXT,
    arriving_today INTEGER NOT NULL DEFAULT 0,
    skip_cleaning_today INTEGER NOT NULL DEFAULT 0,
    last_booking_event_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_number TEXT NOT NULL REFERENCES rooms(room_number) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('cleaning', 'request', 'note')),
    title TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK (status IN ('open', 'done')) DEFAULT 'open',
    source TEXT NOT NULL DEFAULT 'staff',
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_tasks_room_status ON tasks(room_number, status);

CREATE TABLE IF NOT EXISTS guest_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_message TEXT NOT NULL,
    room_number TEXT,
    status TEXT NOT NULL CHECK (status IN ('applied', 'needs_review', 'dismissed')),
    confidence TEXT,
    review_reason TEXT,
    parsed_summary TEXT,
    ai_payload_json TEXT,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);

CREATE TABLE IF NOT EXISTS booking_events (
    event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK (event_type IN ('checkout', 'checkin')),
    room_number TEXT NOT NULL,
    guest_name TEXT,
    occurred_at TEXT NOT NULL,
    received_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('applied', 'duplicate', 'stale_ignored')),
    note TEXT
);
"""


SEED_ROOMS = [
    ("101", 1, "Deluxe King", "occupied", "Aarav Mehta", None, 0, 0),
    ("102", 1, "Standard Queen", "ready", None, None, 1, 0),
    ("103", 1, "Deluxe King", "dirty", None, "Maria", 1, 0),
    ("104", 1, "Twin Suite", "occupied", "Claire Dubois", "Elena", 0, 0),
    ("105", 1, "Standard Queen", "dirty", None, None, 0, 0),
    ("201", 2, "Corner Suite", "occupied", "Kenji Sato", None, 0, 0),
    ("202", 2, "Deluxe King", "ready", None, "Carlos", 1, 0),
    ("203", 2, "Deluxe King", "dirty", None, "Priya", 1, 0),
    ("204", 2, "Standard Queen", "ready", None, None, 0, 0),
    ("205", 2, "Garden Suite", "occupied", "Sofia Alvarez", None, 0, 0),
]

SEED_TASKS = [
    ("103", "cleaning", "Turnover cleaning", "Guest checked out; prepare for arriving guest today.", "open", "system"),
    ("104", "request", "Deliver two feather pillows", "Requested at front desk.", "open", "staff"),
    ("105", "cleaning", "Turnover cleaning", "Standard room reset.", "open", "system"),
    ("203", "cleaning", "Turnover cleaning", "VIP arrival today; inspect minibar as well.", "open", "system"),
]


def init_db(db_path: Path) -> None:
    with transaction(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(booking_events);").fetchall()
        }
        if "guest_name" not in cols:
            conn.execute("ALTER TABLE booking_events ADD COLUMN guest_name TEXT;")
        count = conn.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
        if count == 0:
            _insert_seed_data(conn)


def reset_db(db_path: Path) -> None:
    with transaction(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.execute("DELETE FROM tasks;")
        conn.execute("DELETE FROM guest_requests;")
        conn.execute("DELETE FROM booking_events;")
        conn.execute("DELETE FROM rooms;")
        _insert_seed_data(conn)


def _insert_seed_data(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    for room_number, floor, room_type, status, guest_name, cleaner, arriving, skip in SEED_ROOMS:
        conn.execute(
            """
            INSERT INTO rooms (
                room_number, floor, room_type, status, guest_name,
                assigned_cleaner, arriving_today, skip_cleaning_today,
                last_booking_event_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (room_number, floor, room_type, status, guest_name, cleaner, arriving, skip, now),
        )

    for room_number, kind, title, detail, status, source in SEED_TASKS:
        conn.execute(
            """
            INSERT INTO tasks (room_number, kind, title, detail, status, source, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (room_number, kind, title, detail, status, source, now),
        )
