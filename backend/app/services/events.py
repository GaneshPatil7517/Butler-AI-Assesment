from datetime import datetime, timezone
import json
import sqlite3

from app.db import utc_now_iso
from app.models import BookingEventIn, BookingEventOut
from app.services.housekeeping import (
    DomainError,
    ensure_open_cleaning_task,
    get_room_or_404,
)


def parse_utc_timestamp(raw: str) -> datetime:
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        raise DomainError(
            f"Invalid ISO-8601 timestamp '{raw}'. Expected format like 2027-01-10T10:00:00Z.",
            status_code=422,
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_events_text(raw_text: str) -> list[BookingEventIn]:
    """Parse JSON array, JSONL, or whitespace-separated JSON objects."""
    stripped = raw_text.strip()
    if not stripped:
        raise DomainError("Events payload cannot be empty.", status_code=422)

    if stripped.startswith("["):
        try:
            items = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise DomainError(f"Invalid JSON array: {exc.msg}", status_code=422) from exc
        if not isinstance(items, list) or not items:
            raise DomainError("JSON array must contain at least one event.", status_code=422)
        return [BookingEventIn.model_validate(item) for item in items]

    decoder = json.JSONDecoder()
    idx = 0
    length = len(stripped)
    events: list[BookingEventIn] = []
    while idx < length:
        while idx < length and stripped[idx].isspace():
            idx += 1
        if idx >= length:
            break
        try:
            obj, next_idx = decoder.raw_decode(stripped, idx)
        except json.JSONDecodeError as exc:
            raise DomainError(
                f"Could not parse JSONL near character {idx}: {exc.msg}",
                status_code=422,
            ) from exc
        if not isinstance(obj, dict):
            raise DomainError("Each event must be a JSON object.", status_code=422)
        events.append(BookingEventIn.model_validate(obj))
        idx = next_idx

    if not events:
        raise DomainError("No valid events found in payload.", status_code=422)
    return events


def process_booking_event(
    conn: sqlite3.Connection, event: BookingEventIn
) -> BookingEventOut:
    occurred_dt = parse_utc_timestamp(event.occurred_at)
    occurred_iso = format_utc(occurred_dt)
    received_iso = utc_now_iso()

    existing = conn.execute(
        "SELECT * FROM booking_events WHERE event_id = ?", (event.event_id,)
    ).fetchone()
    if existing is not None:
        return BookingEventOut(
            event_id=event.event_id,
            event_type=event.type,
            room_number=event.room,
            occurred_at=occurred_iso,
            received_at=received_iso,
            outcome="duplicate",
            note=f"Duplicate event '{event.event_id}' ignored (already processed at {existing['received_at']}).",
        )

    room = get_room_or_404(conn, event.room)

    if room.last_booking_event_at is not None:
        latest_dt = parse_utc_timestamp(room.last_booking_event_at)
        if occurred_dt <= latest_dt:
            note = (
                f"Out-of-order event ignored: occurred at {occurred_iso}, "
                f"before/equal to latest room update ({room.last_booking_event_at})."
            )
            conn.execute(
                """
                INSERT INTO booking_events (
                    event_id, event_type, room_number, occurred_at, received_at, outcome, note
                ) VALUES (?, ?, ?, ?, ?, 'stale_ignored', ?)
                """,
                (event.event_id, event.type, event.room, occurred_iso, received_iso, note),
            )
            return BookingEventOut(
                event_id=event.event_id,
                event_type=event.type,
                room_number=event.room,
                occurred_at=occurred_iso,
                received_at=received_iso,
                outcome="stale_ignored",
                note=note,
            )

    if event.type == "checkout":
        conn.execute(
            """
            UPDATE rooms
            SET status = 'dirty',
                guest_name = NULL,
                skip_cleaning_today = 0,
                last_booking_event_at = ?,
                updated_at = ?
            WHERE room_number = ?
            """,
            (occurred_iso, received_iso, event.room),
        )
        ensure_open_cleaning_task(
            conn,
            event.room,
            title="Turnover cleaning",
            detail=f"Triggered by PMS checkout event {event.event_id}.",
            source="pms",
        )
        note = f"Applied checkout for room {event.room}; room marked dirty with cleaning task."
    else:
        guest = event.guest_name.strip() if event.guest_name else None
        conn.execute(
            """
            UPDATE rooms
            SET status = 'occupied',
                guest_name = ?,
                arriving_today = 0,
                skip_cleaning_today = 0,
                last_booking_event_at = ?,
                updated_at = ?
            WHERE room_number = ?
            """,
            (guest or "Checked-in Guest", occurred_iso, received_iso, event.room),
        )
        note = f"Applied check-in for room {event.room}; room marked occupied."

    conn.execute(
        """
        INSERT INTO booking_events (
            event_id, event_type, room_number, occurred_at, received_at, outcome, note
        ) VALUES (?, ?, ?, ?, ?, 'applied', ?)
        """,
        (event.event_id, event.type, event.room, occurred_iso, received_iso, note),
    )

    return BookingEventOut(
        event_id=event.event_id,
        event_type=event.type,
        room_number=event.room,
        occurred_at=occurred_iso,
        received_at=received_iso,
        outcome="applied",
        note=note,
    )
