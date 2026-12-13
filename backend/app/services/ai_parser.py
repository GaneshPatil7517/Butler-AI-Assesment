import json
import sqlite3
from typing import Any, Awaitable, Callable

import httpx
from pydantic import BaseModel, Field

from app.config import Settings
from app.db import utc_now_iso
from app.models import GuestRequestOut, ResolveReviewIn, TaskKind
from app.services.housekeeping import (
    ConflictError,
    DomainError,
    NotFoundError,
    _row_to_guest_request,
    create_task,
    get_room_or_404,
)


class ParsedAction(BaseModel):
    kind: TaskKind = "request"
    title: str = Field(min_length=1, max_length=140)
    detail: str = Field(default="", max_length=500)


class ParsedGuestRequest(BaseModel):
    room_number: str | None = None
    confidence: str = "medium"
    needs_review: bool = False
    review_reason: str | None = None
    skip_cleaning_today: bool = False
    actions: list[ParsedAction] = Field(default_factory=list)
    summary: str = ""


GeminiCaller = Callable[[str, list[dict[str, Any]], Settings], Awaitable[dict[str, Any]]]


RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "room_number": {"type": "STRING", "nullable": True},
        "confidence": {"type": "STRING", "enum": ["high", "medium", "low"]},
        "needs_review": {"type": "BOOLEAN"},
        "review_reason": {"type": "STRING", "nullable": True},
        "skip_cleaning_today": {"type": "BOOLEAN"},
        "actions": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "kind": {"type": "STRING", "enum": ["request", "note", "cleaning"]},
                    "title": {"type": "STRING"},
                    "detail": {"type": "STRING"},
                },
                "required": ["kind", "title", "detail"],
            },
        },
        "summary": {"type": "STRING"},
    },
    "required": [
        "room_number",
        "confidence",
        "needs_review",
        "review_reason",
        "skip_cleaning_today",
        "actions",
        "summary",
    ],
}


def build_prompt(
    message: str,
    explicit_room: str | None,
    rooms_context: list[dict[str, Any]],
) -> str:
    rooms_lines = "\n".join(
        f"- Room {r['room_number']}: status={r['status']}, guest={r['guest_name'] or 'None'}"
        for r in rooms_context
    )
    room_hint = (
        f"The guest/staff selected room {explicit_room}."
        if explicit_room
        else "No room was pre-selected; only set room_number if explicitly stated or unambiguously matched to a guest name below."
    )
    return (
        "You are a careful hotel housekeeping assistant. Convert a guest message into "
        "concrete housekeeping tasks or notes.\n\n"
        "Strict rules:\n"
        "1. NEVER invent a room number, guest name, or request details that are not in the message or room list.\n"
        "2. If the room is missing or ambiguous, set room_number=null, needs_review=true, and explain why in review_reason.\n"
        "3. If the message is gibberish, vague (e.g. 'help please' with no specific item), contradictory, "
        "or asks for something outside housekeeping (e.g. billing dispute, maintenance emergency, medical issue), "
        "set needs_review=true and explain in review_reason.\n"
        "4. If the guest asks to skip cleaning / Do Not Disturb today, set skip_cleaning_today=true and include a concise 'note' action like 'Skip cleaning today'.\n"
        "5. Keep task titles short and actionable for mobile housekeeping staff (e.g. 'Deliver extra towels').\n\n"
        f"Available hotel rooms:\n{rooms_lines}\n\n"
        f"{room_hint}\n\n"
        f"Guest message:\n\"\"\"{message}\"\"\""
    )


async def call_gemini(
    prompt: str,
    rooms_context: list[dict[str, Any]],
    settings: Settings,
) -> dict[str, Any]:
    del rooms_context  # already embedded in prompt
    if not settings.gemini_api_key.strip():
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{settings.gemini_model}:generateContent"
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(
            url,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": settings.gemini_api_key.strip(),
            },
            json=body,
        )
        response.raise_for_status()
        data = response.json()

    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned no candidates.")
    parts = candidates[0].get("content", {}).get("parts") or []
    if not parts or "text" not in parts[0]:
        raise ValueError("Gemini candidate contained no text part.")

    return json.loads(parts[0]["text"])


def _queue_for_review(
    conn: sqlite3.Connection,
    raw_message: str,
    room_number: str | None,
    reason: str,
    confidence: str | None = None,
    ai_payload: dict[str, Any] | None = None,
) -> GuestRequestOut:
    now = utc_now_iso()
    cursor = conn.execute(
        """
        INSERT INTO guest_requests (
            raw_message, room_number, status, confidence,
            review_reason, parsed_summary, ai_payload_json, created_at, resolved_at
        ) VALUES (?, ?, 'needs_review', ?, ?, NULL, ?, ?, NULL)
        """,
        (
            raw_message,
            room_number,
            confidence,
            reason,
            json.dumps(ai_payload) if ai_payload is not None else None,
            now,
        ),
    )
    row = conn.execute(
        "SELECT * FROM guest_requests WHERE id = ?", (cursor.lastrowid,)
    ).fetchone()
    return _row_to_guest_request(row)


async def submit_guest_request(
    db_path,
    message: str,
    explicit_room: str | None,
    settings: Settings,
    gemini_caller: GeminiCaller = call_gemini,
) -> GuestRequestOut:
    from app.db import connect, transaction

    conn = connect(db_path)
    try:
        room_rows = conn.execute(
            "SELECT room_number, status, guest_name FROM rooms ORDER BY room_number ASC"
        ).fetchall()
        rooms_context = [dict(r) for r in room_rows]
        valid_rooms = {r["room_number"] for r in rooms_context}
    finally:
        conn.close()

    if explicit_room is not None and explicit_room not in valid_rooms:
        raise NotFoundError(f"Room {explicit_room} does not exist.")

    prompt = build_prompt(message, explicit_room, rooms_context)

    try:
        raw_ai = await gemini_caller(prompt, rooms_context, settings)
        parsed = ParsedGuestRequest.model_validate(raw_ai)
    except Exception as exc:
        reason = (
            "AI parser unavailable (no API key configured) — queued for staff review."
            if not settings.gemini_api_key.strip() and gemini_caller is call_gemini
            else f"AI parser failed ({type(exc).__name__}) — queued for staff review."
        )
        with transaction(db_path) as tx:
            return _queue_for_review(
                tx,
                raw_message=message,
                room_number=explicit_room,
                reason=reason,
                confidence="low",
            )

    target_room = explicit_room or (parsed.room_number.strip() if parsed.room_number else None)
    payload_dict = parsed.model_dump()

    if not target_room or target_room not in valid_rooms:
        reason = (
            parsed.review_reason
            or (
                f"AI suggested unknown room '{target_room}'; please select the correct room."
                if target_room
                else "No room number was specified or detected; please assign a room."
            )
        )
        with transaction(db_path) as tx:
            return _queue_for_review(
                tx,
                raw_message=message,
                room_number=None,
                reason=reason,
                confidence=parsed.confidence,
                ai_payload=payload_dict,
            )

    has_actionable_output = bool(parsed.actions) or parsed.skip_cleaning_today
    if parsed.needs_review or parsed.confidence == "low" or not has_actionable_output:
        reason = (
            parsed.review_reason
            or "Request appears ambiguous or needs staff confirmation before adding to the board."
        )
        with transaction(db_path) as tx:
            return _queue_for_review(
                tx,
                raw_message=message,
                room_number=target_room,
                reason=reason,
                confidence=parsed.confidence,
                ai_payload=payload_dict,
            )

    with transaction(db_path) as tx:
        now = utc_now_iso()
        created_titles: list[str] = []

        if parsed.skip_cleaning_today:
            tx.execute(
                "UPDATE rooms SET skip_cleaning_today = 1, updated_at = ? WHERE room_number = ?",
                (now, target_room),
            )

        has_skip_note = any(
            "skip" in a.title.lower() and "clean" in a.title.lower()
            for a in parsed.actions
        )
        for action in parsed.actions:
            create_task(
                tx,
                room_number=target_room,
                kind=action.kind,
                title=action.title,
                detail=action.detail,
                source="ai",
            )
            created_titles.append(action.title)

        if parsed.skip_cleaning_today and not has_skip_note:
            create_task(
                tx,
                room_number=target_room,
                kind="note",
                title="Skip cleaning today",
                detail="Guest requested to skip routine cleaning today.",
                source="ai",
            )
            created_titles.append("Skip cleaning today")

        summary = parsed.summary.strip() or (
            f"Room {target_room}: " + ", ".join(created_titles)
        )
        cursor = tx.execute(
            """
            INSERT INTO guest_requests (
                raw_message, room_number, status, confidence,
                review_reason, parsed_summary, ai_payload_json, created_at, resolved_at
            ) VALUES (?, ?, 'applied', ?, NULL, ?, ?, ?, ?)
            """,
            (
                message,
                target_room,
                parsed.confidence,
                summary,
                json.dumps(payload_dict),
                now,
                now,
            ),
        )
        row = tx.execute(
            "SELECT * FROM guest_requests WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _row_to_guest_request(row)


def resolve_guest_request(
    conn: sqlite3.Connection, request_id: int, body: ResolveReviewIn
) -> GuestRequestOut:
    row = conn.execute(
        "SELECT * FROM guest_requests WHERE id = ?", (request_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError(f"Guest request {request_id} does not exist.")
    if row["status"] != "needs_review":
        raise ConflictError(
            f"Guest request {request_id} has already been {row['status']}."
        )

    now = utc_now_iso()
    if body.action == "dismiss":
        conn.execute(
            """
            UPDATE guest_requests
            SET status = 'dismissed', resolved_at = ?
            WHERE id = ?
            """,
            (now, request_id),
        )
        updated = conn.execute(
            "SELECT * FROM guest_requests WHERE id = ?", (request_id,)
        ).fetchone()
        return _row_to_guest_request(updated)

    target_room = (body.room_number or row["room_number"] or "").strip()
    if not target_room:
        raise DomainError("Please select a room before applying this request.", 422)
    get_room_or_404(conn, target_room)

    title = (body.title or "").strip()
    if not title and not body.skip_cleaning_today:
        raise DomainError("Please enter a task or note title.", 422)

    created_parts: list[str] = []
    if body.skip_cleaning_today:
        conn.execute(
            "UPDATE rooms SET skip_cleaning_today = 1, updated_at = ? WHERE room_number = ?",
            (now, target_room),
        )
        if not title:
            title = "Skip cleaning today"
            body_kind: TaskKind = "note"
        else:
            body_kind = body.kind
    else:
        body_kind = body.kind

    if title:
        create_task(
            conn,
            room_number=target_room,
            kind=body_kind,
            title=title,
            detail=body.detail or row["raw_message"],
            source="staff_review",
        )
        created_parts.append(title)

    summary = f"Room {target_room}: " + ", ".join(created_parts)
    conn.execute(
        """
        UPDATE guest_requests
        SET status = 'applied',
            room_number = ?,
            parsed_summary = ?,
            resolved_at = ?
        WHERE id = ?
        """,
        (target_room, summary, now, request_id),
    )
    updated = conn.execute(
        "SELECT * FROM guest_requests WHERE id = ?", (request_id,)
    ).fetchone()
    return _row_to_guest_request(updated)
