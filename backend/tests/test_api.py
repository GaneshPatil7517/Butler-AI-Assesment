from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_client(tmp_path: Path, gemini_caller=None, api_key: str = "test-key") -> TestClient:
    db_file = tmp_path / "test_housekeeping.db"
    settings = Settings(database_path=str(db_file), gemini_api_key=api_key)
    kwargs = {"settings_override": settings}
    if gemini_caller is not None:
        kwargs["gemini_caller"] = gemini_caller
    app = create_app(**kwargs)
    return TestClient(app)


def test_seed_has_10_rooms_and_priority_order(tmp_path: Path):
    with make_client(tmp_path) as client:
        res = client.get("/api/board")
        assert res.status_code == 200
        data = res.json()
        rooms = data["rooms"]
        assert len(rooms) == 10
        numbers = {r["room_number"] for r in rooms}
        assert {"101", "102", "103"}.issubset(numbers)

        # Priority stretch goal: arriving_today rooms come first
        arriving_flags = [r["arriving_today"] for r in rooms]
        first_non_arriving = arriving_flags.index(False)
        assert all(arriving_flags[:first_non_arriving])
        assert not any(arriving_flags[first_non_arriving:])


def test_checkout_creates_task_and_completing_task_makes_room_ready(tmp_path: Path):
    with make_client(tmp_path) as client:
        # 101 starts occupied
        res = client.post("/api/rooms/101/checkout")
        assert res.status_code == 200
        room = res.json()
        assert room["status"] == "dirty"
        assert room["guest_name"] is None
        cleaning_tasks = [t for t in room["tasks"] if t["kind"] == "cleaning" and t["status"] == "open"]
        assert len(cleaning_tasks) == 1

        # Assigning a cleaner works
        assign_res = client.patch("/api/rooms/101/cleaner", json={"cleaner": "Maria"})
        assert assign_res.status_code == 200
        assert assign_res.json()["assigned_cleaner"] == "Maria"

        # Completing the cleaning task transitions room to ready
        task_id = cleaning_tasks[0]["id"]
        done_res = client.patch(f"/api/tasks/{task_id}", json={"status": "done"})
        assert done_res.status_code == 200
        updated = done_res.json()
        assert updated["status"] == "ready"
        assert updated["tasks"][0]["status"] == "done"


def test_validation_and_error_states(tmp_path: Path):
    with make_client(tmp_path) as client:
        assert client.get("/api/rooms/999").status_code == 404
        # 102 starts ready; checking out a ready room should fail cleanly with 409
        res = client.post("/api/rooms/102/checkout")
        assert res.status_code == 409
        assert "detail" in res.json()

        # 103 starts dirty; checking in a dirty room should fail with 409
        res = client.post("/api/rooms/103/checkin", json={"guest_name": "Test"})
        assert res.status_code == 409


def test_messy_updates_sample_events_jsonl(tmp_path: Path):
    sample_jsonl = """
    {"event_id": "e1", "type": "checkout", "room": "101", "occurred_at": "2027-01-10T10:00:00Z"}
    {"event_id": "e1", "type": "checkout", "room": "101", "occurred_at": "2027-01-10T10:00:00Z"}
    {"event_id": "e2", "type": "checkin", "room": "102", "occurred_at": "2027-01-10T14:00:00Z"}
    {"event_id": "e3", "type": "checkout", "room": "102", "occurred_at": "2027-01-10T09:00:00Z"}
    """
    with make_client(tmp_path) as client:
        res = client.post("/api/events/jsonl", json={"jsonl": sample_jsonl})
        assert res.status_code == 200
        outcomes = [e["outcome"] for e in res.json()]
        assert outcomes == ["applied", "duplicate", "applied", "stale_ignored"]

        room_101 = client.get("/api/rooms/101").json()
        assert room_101["status"] == "dirty"
        open_cleaning = [
            t for t in room_101["tasks"] if t["kind"] == "cleaning" and t["status"] == "open"
        ]
        assert len(open_cleaning) == 1

        room_102 = client.get("/api/rooms/102").json()
        assert room_102["status"] == "occupied"


def test_ai_guest_request_applies_tasks_and_skip_cleaning(tmp_path: Path):
    async def fake_gemini(_prompt, _rooms, _settings):
        return {
            "room_number": "104",
            "confidence": "high",
            "needs_review": False,
            "review_reason": None,
            "skip_cleaning_today": True,
            "actions": [
                {
                    "kind": "request",
                    "title": "Deliver extra towels",
                    "detail": "Guest requested extra towels.",
                },
                {
                    "kind": "note",
                    "title": "Skip cleaning today",
                    "detail": "Guest asked to skip cleaning today.",
                },
            ],
            "summary": "Deliver extra towels and skip cleaning today for room 104.",
        }

    with make_client(tmp_path, gemini_caller=fake_gemini) as client:
        res = client.post(
            "/api/guest-requests",
            json={
                "room_number": "104",
                "message": "Can I have extra towels, and please skip cleaning today.",
            },
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "applied"
        assert body["room_number"] == "104"

        room_104 = client.get("/api/rooms/104").json()
        assert room_104["skip_cleaning_today"] is True
        titles = {t["title"] for t in room_104["tasks"]}
        assert "Deliver extra towels" in titles
        assert "Skip cleaning today" in titles


def test_ai_failure_and_ambiguous_request_go_to_staff_review(tmp_path: Path):
    async def failing_gemini(_prompt, _rooms, _settings):
        raise RuntimeError("Upstream 503")

    with make_client(tmp_path, gemini_caller=failing_gemini) as client:
        res = client.post(
            "/api/guest-requests",
            json={"message": "Need fresh towels please"},
        )
        assert res.status_code == 200
        req = res.json()
        assert req["status"] == "needs_review"
        assert "failed" in req["review_reason"].lower()

        board = client.get("/api/board").json()
        assert len(board["review_queue"]) == 1

        # Staff resolves the review item onto room 101
        resolve_res = client.post(
            f"/api/guest-requests/{req['id']}/resolve",
            json={
                "action": "apply",
                "room_number": "101",
                "kind": "request",
                "title": "Deliver fresh towels",
                "detail": "Resolved from staff review queue.",
            },
        )
        assert resolve_res.status_code == 200
        assert resolve_res.json()["status"] == "applied"

        room_101 = client.get("/api/rooms/101").json()
        assert any(t["title"] == "Deliver fresh towels" for t in room_101["tasks"])


def test_ai_hallucinated_room_cannot_silently_apply(tmp_path: Path):
    async def hallucinating_gemini(_prompt, _rooms, _settings):
        return {
            "room_number": "999",
            "confidence": "high",
            "needs_review": False,
            "review_reason": None,
            "skip_cleaning_today": False,
            "actions": [{"kind": "request", "title": "Extra soap", "detail": ""}],
            "summary": "Extra soap for 999",
        }

    with make_client(tmp_path, gemini_caller=hallucinating_gemini) as client:
        res = client.post(
            "/api/guest-requests",
            json={"message": "Please send extra soap"},
        )
        assert res.status_code == 200
        req = res.json()
        assert req["status"] == "needs_review"
        assert req["room_number"] is None


def test_missing_api_key_queues_request_safely(tmp_path: Path):
    with make_client(tmp_path, api_key="") as client:
        res = client.post(
            "/api/guest-requests",
            json={"room_number": "101", "message": "Extra pillows please"},
        )
        assert res.status_code == 200
        req = res.json()
        assert req["status"] == "needs_review"
        assert req["room_number"] == "101"
        assert "no api key configured" in req["review_reason"].lower()


def test_built_frontend_spa_is_served(tmp_path: Path):
    dist_index = Path(__file__).resolve().parents[2] / "frontend" / "dist" / "index.html"
    if not dist_index.is_file():
        return
    with make_client(tmp_path) as client:
        res = client.get("/")
        assert res.status_code == 200
        assert "Butler Housekeeping" in res.text


def test_event_reconciliation_closes_stale_pms_task_on_newer_checkin(tmp_path: Path):
    with make_client(tmp_path) as client:
        res = client.post(
            "/api/events",
            json=[
                {
                    "event_id": "r1",
                    "type": "checkout",
                    "room": "101",
                    "occurred_at": "2027-01-11T10:00:00Z",
                },
                {
                    "event_id": "r2",
                    "type": "checkin",
                    "room": "101",
                    "guest_name": "Neha Kapoor",
                    "occurred_at": "2027-01-11T14:00:00Z",
                },
                {
                    "event_id": "r3",
                    "type": "checkout",
                    "room": "101",
                    "occurred_at": "2027-01-11T09:00:00Z",
                },
            ],
        )
        assert res.status_code == 200
        assert [e["outcome"] for e in res.json()] == [
            "applied",
            "applied",
            "stale_ignored",
        ]
        room_101 = client.get("/api/rooms/101").json()
        assert room_101["status"] == "occupied"
        assert room_101["guest_name"] == "Neha Kapoor"
        open_pms_cleaning = [
            t
            for t in room_101["tasks"]
            if t["kind"] == "cleaning" and t["source"] == "pms" and t["status"] == "open"
        ]
        assert len(open_pms_cleaning) == 0


def test_sse_broadcaster_notifies_subscribers():
    import asyncio
    import json
    from app.services.realtime import BoardBroadcaster

    async def exercise():
        broadcaster = BoardBroadcaster()
        broadcaster.bind_loop(asyncio.get_running_loop())
        stream = broadcaster.subscribe()
        first = await anext(stream)
        assert "event: connected" in first

        broadcaster.publish("checkout", "101")
        msg = await anext(stream)
        assert msg.startswith("data: ")
        payload = json.loads(msg.removeprefix("data: ").strip())
        assert payload == {"reason": "checkout", "room_number": "101"}
        await stream.aclose()

    asyncio.run(exercise())


def test_ai_eval_dataset_validates_with_runner(tmp_path: Path):
    import asyncio
    from evals.run_eval import evaluate_case, load_cases

    cases = load_cases()
    assert len(cases) >= 8

    async def deterministic_caller(prompt, _rooms, _settings):
        if "999" in prompt:
            return {
                "room_number": "999",
                "confidence": "high",
                "needs_review": False,
                "review_reason": None,
                "skip_cleaning_today": False,
                "actions": [{"kind": "request", "title": "Extra blankets", "detail": ""}],
                "summary": "Extra blankets for 999",
            }
        return {
            "room_number": "104",
            "confidence": "high",
            "needs_review": False,
            "review_reason": None,
            "skip_cleaning_today": True,
            "actions": [
                {"kind": "request", "title": "Deliver extra towels", "detail": ""}
            ],
            "summary": "Deliver extra towels and skip cleaning",
        }

    settings = Settings(database_path=str(tmp_path / "unused.db"), gemini_api_key="test")
    res_ok = asyncio.run(evaluate_case(cases[0], settings, deterministic_caller))
    assert res_ok.passed is True

    unknown_case = next(c for c in cases if c["id"] == "unknown_room_guard")
    res_guard = asyncio.run(evaluate_case(unknown_case, settings, deterministic_caller))
    assert res_guard.passed is True


