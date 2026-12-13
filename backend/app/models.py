from typing import Literal

from pydantic import BaseModel, Field, field_validator


RoomStatus = Literal["occupied", "dirty", "ready"]
TaskKind = Literal["cleaning", "request", "note"]
TaskStatus = Literal["open", "done"]
GuestRequestStatus = Literal["applied", "needs_review", "dismissed"]
BookingEventType = Literal["checkout", "checkin"]
BookingEventOutcome = Literal["applied", "duplicate", "stale_ignored"]


class TaskOut(BaseModel):
    id: int
    room_number: str
    kind: TaskKind
    title: str
    detail: str
    status: TaskStatus
    source: str
    created_at: str
    completed_at: str | None = None


class RoomOut(BaseModel):
    room_number: str
    floor: int
    room_type: str
    status: RoomStatus
    guest_name: str | None = None
    assigned_cleaner: str | None = None
    arriving_today: bool = False
    skip_cleaning_today: bool = False
    last_booking_event_at: str | None = None
    updated_at: str
    tasks: list[TaskOut] = Field(default_factory=list)


class GuestRequestOut(BaseModel):
    id: int
    raw_message: str
    room_number: str | None = None
    status: GuestRequestStatus
    confidence: str | None = None
    review_reason: str | None = None
    parsed_summary: str | None = None
    ai_payload: dict | None = None
    created_at: str
    resolved_at: str | None = None


class BookingEventOut(BaseModel):
    event_id: str
    event_type: BookingEventType
    room_number: str
    occurred_at: str
    received_at: str
    outcome: BookingEventOutcome
    note: str | None = None


class BoardOut(BaseModel):
    rooms: list[RoomOut]
    cleaners: list[str]
    review_queue: list[GuestRequestOut]
    recent_events: list[BookingEventOut]


class AssignCleanerIn(BaseModel):
    cleaner: str | None = Field(default=None, max_length=60)

    @field_validator("cleaner")
    @classmethod
    def normalize_cleaner(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CheckInIn(BaseModel):
    guest_name: str | None = Field(default=None, max_length=80)

    @field_validator("guest_name")
    @classmethod
    def normalize_guest(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class CreateTaskIn(BaseModel):
    kind: TaskKind = "request"
    title: str = Field(min_length=1, max_length=140)
    detail: str = Field(default="", max_length=500)

    @field_validator("title", "detail")
    @classmethod
    def strip_text(cls, value: str) -> str:
        return value.strip()


class UpdateTaskIn(BaseModel):
    status: TaskStatus


class GuestRequestIn(BaseModel):
    message: str = Field(min_length=1, max_length=1000)
    room_number: str | None = Field(default=None, max_length=10)

    @field_validator("message")
    @classmethod
    def validate_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Guest message cannot be empty.")
        return cleaned

    @field_validator("room_number")
    @classmethod
    def normalize_room(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class ResolveReviewIn(BaseModel):
    action: Literal["apply", "dismiss"]
    room_number: str | None = Field(default=None, max_length=10)
    kind: TaskKind = "request"
    title: str | None = Field(default=None, max_length=140)
    detail: str = Field(default="", max_length=500)
    skip_cleaning_today: bool = False


class BookingEventIn(BaseModel):
    event_id: str = Field(min_length=1, max_length=120)
    type: BookingEventType
    room: str = Field(min_length=1, max_length=10)
    occurred_at: str = Field(min_length=1, max_length=64)
    guest_name: str | None = Field(default=None, max_length=80)


class BatchEventsIn(BaseModel):
    events: list[BookingEventIn] = Field(min_length=1, max_length=100)
