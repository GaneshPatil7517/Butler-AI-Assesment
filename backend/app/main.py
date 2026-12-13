import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Union

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.config import Settings, get_settings
from app.db import connect, init_db, reset_db, transaction
from app.models import (
    AssignCleanerIn,
    BatchEventsIn,
    BoardOut,
    BookingEventIn,
    BookingEventOut,
    CheckInIn,
    CreateTaskIn,
    GuestRequestIn,
    GuestRequestOut,
    ResolveReviewIn,
    RoomOut,
    UpdateTaskIn,
)
from app.services.ai_parser import (
    GeminiCaller,
    call_gemini,
    resolve_guest_request,
    submit_guest_request,
)
from app.services.events import parse_events_text, process_booking_event
from app.services.housekeeping import (
    DomainError,
    assign_cleaner,
    checkin_room,
    checkout_room,
    create_task,
    get_board,
    get_room_or_404,
    mark_room_cleaned,
    update_task_status,
)
from app.services.realtime import BoardBroadcaster, sse_headers


class JsonlEventsIn(BaseModel):
    jsonl: str


def create_app(
    settings_override: Settings | None = None,
    gemini_caller: GeminiCaller = call_gemini,
) -> FastAPI:
    settings = settings_override or get_settings()
    broadcaster = BoardBroadcaster()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        broadcaster.bind_loop(asyncio.get_running_loop())
        init_db(settings.resolved_db_path)
        yield

    app = FastAPI(
        title="Butler Housekeeping API",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.gemini_caller = gemini_caller
    app.state.broadcaster = broadcaster

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(DomainError)
    async def domain_error_handler(_request: Request, exc: DomainError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
        )

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "ai_configured": bool(app.state.settings.gemini_api_key.strip()),
        }

    @app.get("/api/board", response_model=BoardOut)
    def api_get_board():
        conn = connect(app.state.settings.resolved_db_path)
        try:
            return get_board(conn)
        finally:
            conn.close()

    @app.get("/api/board/stream")
    async def api_stream_board():
        return StreamingResponse(
            app.state.broadcaster.subscribe(),
            media_type="text/event-stream",
            headers=sse_headers(),
        )

    @app.get("/api/rooms", response_model=list[RoomOut])
    def api_list_rooms():
        conn = connect(app.state.settings.resolved_db_path)
        try:
            return get_board(conn).rooms
        finally:
            conn.close()

    @app.get("/api/rooms/{room_number}", response_model=RoomOut)
    def api_get_room(room_number: str):
        conn = connect(app.state.settings.resolved_db_path)
        try:
            return get_room_or_404(conn, room_number)
        finally:
            conn.close()

    @app.patch("/api/rooms/{room_number}/cleaner", response_model=RoomOut)
    def api_assign_cleaner(room_number: str, body: AssignCleanerIn):
        with transaction(app.state.settings.resolved_db_path) as conn:
            room = assign_cleaner(conn, room_number, body.cleaner)
        app.state.broadcaster.publish("cleaner_assigned", room_number)
        return room

    @app.post("/api/rooms/{room_number}/checkout", response_model=RoomOut)
    def api_checkout_room(room_number: str):
        with transaction(app.state.settings.resolved_db_path) as conn:
            room = checkout_room(conn, room_number)
        app.state.broadcaster.publish("checkout", room_number)
        return room

    @app.post("/api/rooms/{room_number}/cleaned", response_model=RoomOut)
    def api_mark_room_cleaned(room_number: str):
        with transaction(app.state.settings.resolved_db_path) as conn:
            room = mark_room_cleaned(conn, room_number)
        app.state.broadcaster.publish("cleaned", room_number)
        return room

    @app.post("/api/rooms/{room_number}/checkin", response_model=RoomOut)
    def api_checkin_room(room_number: str, body: CheckInIn | None = None):
        guest_name = body.guest_name if body else None
        with transaction(app.state.settings.resolved_db_path) as conn:
            room = checkin_room(conn, room_number, guest_name)
        app.state.broadcaster.publish("checkin", room_number)
        return room

    @app.post("/api/rooms/{room_number}/tasks", response_model=RoomOut)
    def api_create_task(room_number: str, body: CreateTaskIn):
        with transaction(app.state.settings.resolved_db_path) as conn:
            create_task(
                conn,
                room_number=room_number,
                kind=body.kind,
                title=body.title,
                detail=body.detail,
                source="staff",
            )
            room = get_room_or_404(conn, room_number)
        app.state.broadcaster.publish("task_created", room_number)
        return room

    @app.patch("/api/tasks/{task_id}", response_model=RoomOut)
    def api_update_task(task_id: int, body: UpdateTaskIn):
        with transaction(app.state.settings.resolved_db_path) as conn:
            room = update_task_status(conn, task_id, body.status)
        app.state.broadcaster.publish("task_updated", room.room_number)
        return room

    @app.post("/api/guest-requests", response_model=GuestRequestOut)
    async def api_submit_guest_request(body: GuestRequestIn):
        req = await submit_guest_request(
            db_path=app.state.settings.resolved_db_path,
            message=body.message,
            explicit_room=body.room_number,
            settings=app.state.settings,
            gemini_caller=app.state.gemini_caller,
        )
        app.state.broadcaster.publish("guest_request", req.room_number)
        return req

    @app.post(
        "/api/guest-requests/{request_id}/resolve",
        response_model=GuestRequestOut,
    )
    def api_resolve_guest_request(request_id: int, body: ResolveReviewIn):
        with transaction(app.state.settings.resolved_db_path) as conn:
            req = resolve_guest_request(conn, request_id, body)
        app.state.broadcaster.publish("guest_request_resolved", req.room_number)
        return req

    @app.post("/api/events", response_model=list[BookingEventOut])
    def api_process_events(
        payload: Union[BookingEventIn, list[BookingEventIn], BatchEventsIn],
    ):
        if isinstance(payload, BookingEventIn):
            events = [payload]
        elif isinstance(payload, BatchEventsIn):
            events = payload.events
        else:
            events = payload

        with transaction(app.state.settings.resolved_db_path) as conn:
            results = [process_booking_event(conn, event) for event in events]
        app.state.broadcaster.publish("booking_events")
        return results

    @app.post("/api/events/jsonl", response_model=list[BookingEventOut])
    def api_process_events_jsonl(payload: JsonlEventsIn):
        events = parse_events_text(payload.jsonl)
        with transaction(app.state.settings.resolved_db_path) as conn:
            results = [process_booking_event(conn, event) for event in events]
        app.state.broadcaster.publish("booking_events")
        return results

    @app.post("/api/demo/reset", response_model=BoardOut)
    def api_reset_demo():
        db_path = app.state.settings.resolved_db_path
        reset_db(db_path)
        conn = connect(db_path)
        try:
            board = get_board(conn)
        finally:
            conn.close()
        app.state.broadcaster.publish("demo_reset")
        return board

    # Serve built Vue SPA when running in production / single-container Docker
    dist_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if dist_dir.is_dir():
        assets_dir = dist_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str):
            candidate = dist_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(dist_dir / "index.html"))

    return app


app = create_app()
