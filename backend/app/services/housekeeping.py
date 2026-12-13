import json
import sqlite3

from app.db import CLEANERS, utc_now_iso
from app.models import (
    BoardOut,
    BookingEventOut,
    GuestRequestOut,
    RoomOut,
    TaskKind,
    TaskOut,
    TaskStatus,
)


class DomainError(Exception):
    """Base domain error with HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class NotFoundError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=404)


class ConflictError(DomainError):
    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=409)


def _row_to_task(row: sqlite3.Row) -> TaskOut:
    return TaskOut(
        id=row["id"],
        room_number=row["room_number"],
        kind=row["kind"],
        title=row["title"],
        detail=row["detail"],
        status=row["status"],
        source=row["source"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )


def _row_to_guest_request(row: sqlite3.Row) -> GuestRequestOut:
    payload = None
    if row["ai_payload_json"]:
        try:
            payload = json.loads(row["ai_payload_json"])
        except json.JSONDecodeError:
            payload = None
    return GuestRequestOut(
        id=row["id"],
        raw_message=row["raw_message"],
        room_number=row["room_number"],
        status=row["status"],
        confidence=row["confidence"],
        review_reason=row["review_reason"],
        parsed_summary=row["parsed_summary"],
        ai_payload=payload,
        created_at=row["created_at"],
        resolved_at=row["resolved_at"],
    )


def get_room_or_404(conn: sqlite3.Connection, room_number: str) -> RoomOut:
    row = conn.execute(
        "SELECT * FROM rooms WHERE room_number = ?", (room_number,)
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Room {room_number} does not exist.")

    task_rows = conn.execute(
        """
        SELECT * FROM tasks
        WHERE room_number = ?
        ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, id DESC
        """,
        (room_number,),
    ).fetchall()

    return RoomOut(
        room_number=row["room_number"],
        floor=row["floor"],
        room_type=row["room_type"],
        status=row["status"],
        guest_name=row["guest_name"],
        assigned_cleaner=row["assigned_cleaner"],
        arriving_today=bool(row["arriving_today"]),
        skip_cleaning_today=bool(row["skip_cleaning_today"]),
        last_booking_event_at=row["last_booking_event_at"],
        updated_at=row["updated_at"],
        tasks=[_row_to_task(t) for t in task_rows],
    )


def get_board(conn: sqlite3.Connection) -> BoardOut:
    room_rows = conn.execute(
        """
        SELECT * FROM rooms
        ORDER BY arriving_today DESC, room_number ASC
        """
    ).fetchall()

    task_rows = conn.execute(
        """
        SELECT * FROM tasks
        ORDER BY CASE status WHEN 'open' THEN 0 ELSE 1 END, id DESC
        """
    ).fetchall()

    tasks_by_room: dict[str, list[TaskOut]] = {}
    for row in task_rows:
        tasks_by_room.setdefault(row["room_number"], []).append(_row_to_task(row))

    rooms = [
        RoomOut(
            room_number=r["room_number"],
            floor=r["floor"],
            room_type=r["room_type"],
            status=r["status"],
            guest_name=r["guest_name"],
            assigned_cleaner=r["assigned_cleaner"],
            arriving_today=bool(r["arriving_today"]),
            skip_cleaning_today=bool(r["skip_cleaning_today"]),
            last_booking_event_at=r["last_booking_event_at"],
            updated_at=r["updated_at"],
            tasks=tasks_by_room.get(r["room_number"], []),
        )
        for r in room_rows
    ]

    review_rows = conn.execute(
        """
        SELECT * FROM guest_requests
        WHERE status = 'needs_review'
        ORDER BY id DESC
        """
    ).fetchall()

    event_rows = conn.execute(
        """
        SELECT * FROM booking_events
        ORDER BY received_at DESC, rowid DESC
        LIMIT 25
        """
    ).fetchall()

    return BoardOut(
        rooms=rooms,
        cleaners=CLEANERS,
        review_queue=[_row_to_guest_request(r) for r in review_rows],
        recent_events=[
            BookingEventOut(
                event_id=e["event_id"],
                event_type=e["event_type"],
                room_number=e["room_number"],
                occurred_at=e["occurred_at"],
                received_at=e["received_at"],
                outcome=e["outcome"],
                note=e["note"],
            )
            for e in event_rows
        ],
    )


def assign_cleaner(
    conn: sqlite3.Connection, room_number: str, cleaner: str | None
) -> RoomOut:
    get_room_or_404(conn, room_number)
    now = utc_now_iso()
    conn.execute(
        "UPDATE rooms SET assigned_cleaner = ?, updated_at = ? WHERE room_number = ?",
        (cleaner, now, room_number),
    )
    return get_room_or_404(conn, room_number)


def ensure_open_cleaning_task(
    conn: sqlite3.Connection,
    room_number: str,
    title: str = "Turnover cleaning",
    detail: str = "Standard room turnover after guest checkout.",
    source: str = "system",
) -> None:
    existing = conn.execute(
        """
        SELECT id FROM tasks
        WHERE room_number = ? AND kind = 'cleaning' AND status = 'open'
        LIMIT 1
        """,
        (room_number,),
    ).fetchone()
    if existing is None:
        conn.execute(
            """
            INSERT INTO tasks (room_number, kind, title, detail, status, source, created_at)
            VALUES (?, 'cleaning', ?, ?, 'open', ?, ?)
            """,
            (room_number, title, detail, source, utc_now_iso()),
        )


def checkout_room(conn: sqlite3.Connection, room_number: str) -> RoomOut:
    room = get_room_or_404(conn, room_number)
    if room.status != "occupied":
        raise ConflictError(
            f"Room {room_number} is {room.status}; only occupied rooms can be checked out."
        )
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE rooms
        SET status = 'dirty', guest_name = NULL, skip_cleaning_today = 0, updated_at = ?
        WHERE room_number = ?
        """,
        (now, room_number),
    )
    ensure_open_cleaning_task(conn, room_number)
    return get_room_or_404(conn, room_number)


def mark_room_cleaned(conn: sqlite3.Connection, room_number: str) -> RoomOut:
    room = get_room_or_404(conn, room_number)
    if room.status == "occupied":
        raise ConflictError(
            f"Room {room_number} is currently occupied. Check the guest out first."
        )
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE tasks
        SET status = 'done', completed_at = ?
        WHERE room_number = ? AND kind = 'cleaning' AND status = 'open'
        """,
        (now, room_number),
    )
    conn.execute(
        "UPDATE rooms SET status = 'ready', updated_at = ? WHERE room_number = ?",
        (now, room_number),
    )
    return get_room_or_404(conn, room_number)


def checkin_room(
    conn: sqlite3.Connection, room_number: str, guest_name: str | None = None
) -> RoomOut:
    room = get_room_or_404(conn, room_number)
    if room.status == "dirty":
        raise ConflictError(
            f"Room {room_number} is dirty. Complete cleaning before checking a guest in."
        )
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE rooms
        SET status = 'occupied',
            guest_name = ?,
            arriving_today = 0,
            skip_cleaning_today = 0,
            updated_at = ?
        WHERE room_number = ?
        """,
        (guest_name or "Checked-in Guest", now, room_number),
    )
    return get_room_or_404(conn, room_number)


def create_task(
    conn: sqlite3.Connection,
    room_number: str,
    kind: TaskKind,
    title: str,
    detail: str = "",
    source: str = "staff",
) -> TaskOut:
    get_room_or_404(conn, room_number)
    now = utc_now_iso()
    cursor = conn.execute(
        """
        INSERT INTO tasks (room_number, kind, title, detail, status, source, created_at)
        VALUES (?, ?, ?, ?, 'open', ?, ?)
        """,
        (room_number, kind, title, detail, source, now),
    )
    conn.execute(
        "UPDATE rooms SET updated_at = ? WHERE room_number = ?", (now, room_number)
    )
    row = conn.execute(
        "SELECT * FROM tasks WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return _row_to_task(row)


def update_task_status(
    conn: sqlite3.Connection, task_id: int, status: TaskStatus
) -> RoomOut:
    task_row = conn.execute(
        "SELECT * FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if task_row is None:
        raise NotFoundError(f"Task {task_id} does not exist.")

    now = utc_now_iso()
    completed_at = now if status == "done" else None
    conn.execute(
        "UPDATE tasks SET status = ?, completed_at = ? WHERE id = ?",
        (status, completed_at, task_id),
    )

    room_number = task_row["room_number"]
    room = get_room_or_404(conn, room_number)

    if task_row["kind"] == "cleaning":
        remaining_open = conn.execute(
            """
            SELECT COUNT(*) FROM tasks
            WHERE room_number = ? AND kind = 'cleaning' AND status = 'open'
            """,
            (room_number,),
        ).fetchone()[0]

        if status == "done" and room.status == "dirty" and remaining_open == 0:
            conn.execute(
                "UPDATE rooms SET status = 'ready', updated_at = ? WHERE room_number = ?",
                (now, room_number),
            )
        elif status == "open" and room.status == "ready":
            conn.execute(
                "UPDATE rooms SET status = 'dirty', updated_at = ? WHERE room_number = ?",
                (now, room_number),
            )
        else:
            conn.execute(
                "UPDATE rooms SET updated_at = ? WHERE room_number = ?",
                (now, room_number),
            )
    else:
        conn.execute(
            "UPDATE rooms SET updated_at = ? WHERE room_number = ?", (now, room_number)
        )

    return get_room_or_404(conn, room_number)
