import argparse
import asyncio
from dataclasses import dataclass
import json
from pathlib import Path
import tempfile
from typing import Any

from app.config import Settings, get_settings
from app.db import connect, init_db
from app.services.ai_parser import GeminiCaller, call_gemini, submit_guest_request
from app.services.housekeeping import get_room_or_404


CASES_PATH = Path(__file__).resolve().parent / "cases.json"


@dataclass
class EvalResult:
    case_id: str
    passed: bool
    reason: str


def load_cases(path: Path = CASES_PATH) -> list[dict[str, Any]]:
    return json.loads(path.read_text(encoding="utf-8"))


async def evaluate_case(
    case: dict[str, Any],
    settings: Settings,
    gemini_caller: GeminiCaller = call_gemini,
) -> EvalResult:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "eval.db"
        init_db(db_path)

        req = await submit_guest_request(
            db_path=db_path,
            message=case["message"],
            explicit_room=case.get("explicit_room"),
            settings=settings,
            gemini_caller=gemini_caller,
        )

        if req.status != case["expected_status"]:
            return EvalResult(
                case["id"],
                False,
                f"expected status={case['expected_status']}, got {req.status} (reason={req.review_reason})",
            )

        if "expected_room" in case and req.room_number != case["expected_room"]:
            return EvalResult(
                case["id"],
                False,
                f"expected room={case['expected_room']}, got {req.room_number}",
            )

        if req.status == "applied" and req.room_number:
            conn = connect(db_path)
            try:
                room = get_room_or_404(conn, req.room_number)
            finally:
                conn.close()

            if (
                "expected_skip_cleaning" in case
                and room.skip_cleaning_today != case["expected_skip_cleaning"]
            ):
                return EvalResult(
                    case["id"],
                    False,
                    f"expected skip_cleaning_today={case['expected_skip_cleaning']}, got {room.skip_cleaning_today}",
                )

            keywords = case.get("expected_keywords") or []
            haystack = " ".join(
                [req.parsed_summary or ""]
                + [f"{t.title} {t.detail}" for t in room.tasks]
            ).lower()
            missing = [kw for kw in keywords if kw.lower() not in haystack]
            if missing:
                return EvalResult(
                    case["id"],
                    False,
                    f"missing expected keywords {missing} in tasks/summary",
                )

        return EvalResult(case["id"], True, "ok")


async def run_suite(
    settings: Settings,
    gemini_caller: GeminiCaller = call_gemini,
    cases_path: Path = CASES_PATH,
) -> list[EvalResult]:
    cases = load_cases(cases_path)
    results: list[EvalResult] = []
    for case in cases:
        results.append(await evaluate_case(case, settings, gemini_caller))
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Butler AI guest parser evaluations.")
    parser.add_argument(
        "--live",
        action="store_true",
        help="Call the live Gemini API using GEMINI_API_KEY from settings.",
    )
    args = parser.parse_args()

    settings = get_settings()
    if args.live and not settings.gemini_api_key.strip():
        print("GEMINI_API_KEY is not set; cannot run --live eval.")
        return 1

    if not args.live:
        print("Pass --live to evaluate against Gemini (or run pytest for mocked eval checks).")
        return 0

    results = asyncio.run(run_suite(settings))
    passed = sum(1 for r in results if r.passed)
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        print(f"[{mark}] {r.case_id}: {r.reason}")
    print(f"\nScore: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
