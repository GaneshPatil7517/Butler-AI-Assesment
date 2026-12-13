# Butler Housekeeping Board

A mobile-first hotel housekeeping board built with **Python (FastAPI)**, **SQLite**, **Vue 3 + TypeScript**, and **Google Gemini** for structured guest request parsing.

## Features

- **Housekeeping Board (`Occupied`, `Dirty`, `Ready`)**:
  - 10 pre-seeded rooms (`101`–`105`, `201`–`205`) with realistic statuses, tasks, and cleaner roster (`Maria`, `Elena`, `Priya`, `Carlos`).
  - Tap any room to view details, assign a cleaner, check a guest out (automatically sets room `dirty` + creates a cleaning task), complete tasks (completing the cleaning task marks the room `ready`), or add notes/tasks.
  - Phone-friendly layout with status filter tabs and a slide-up room sheet.
  - Loading skeletons, empty states, and inline error recovery.
- **AI Guest Request Parser (Gemini + Staff Review Fallback)**:
  - Converts natural-language requests (e.g. *"Can I have extra towels, and please skip cleaning today."*) into room tasks/notes via Gemini structured JSON output.
  - **Nothing is lost or invented**: if the room is ambiguous, the request is unclear, or the Gemini API key is missing/fails, the request is saved in the **Needs Review** queue for 1-tap staff resolution.
- **Stretch Goals Included**:
  - **Priority**: Rooms with `arriving_today` are surfaced first in each status group.
  - **Messy Booking Updates (`POST /api/events` & `POST /api/events/jsonl`)**: Deduplicates by `event_id` and ignores out-of-order events whose `occurred_at` precedes the room's latest applied event.

## Local Development

### 1. Backend
```powershell
cd backend
pip install -r requirements.txt
# Optional: copy ../.env.example to ../.env and set GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`. Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`.

### 3. Tests
```powershell
$env:PYTHONPATH = "backend"
python -m pytest backend/tests -v
```

## Single-Container Deployment (Google Cloud Run / Render / Railway)

The `Dockerfile` builds the Vue 3 static bundle and serves both the API and SPA from FastAPI on `$PORT` (default `8080`).

Environment variables:
- `GEMINI_API_KEY` — Your Google Gemini API key (keep private; never commit `.env`).
- `GEMINI_MODEL` — Optional, defaults to `gemini-3.5-flash-lite`.
- `DATABASE_PATH` — Optional SQLite path (defaults to `backend/housekeeping.db`).

## CI/CD (GitHub Actions)

- **CI ([.github/workflows/ci.yml](.github/workflows/ci.yml))**: Runs on every push and pull request to `main`:
  - Backend unit/API tests (`pytest`)
  - Frontend tests (`vitest run`), typecheck, and production build (`vue-tsc -b && vite build`)
  - Full multi-stage `docker build` verification
- **CD to AWS EC2 ([.github/workflows/deploy-aws.yml](.github/workflows/deploy-aws.yml))**: Connects over SSH to pull `main`, rebuild the Docker container, and restart it while preserving SQLite data in `~/butler-data`.
  - Trigger manually via **Actions → Deploy to AWS EC2 → Run workflow**, or set repository variable `ENABLE_EC2_DEPLOY=true` to auto-deploy on `main`.
  - Required GitHub **Secrets**: `EC2_HOST` (e.g. `3.110.191.197`), `EC2_SSH_KEY`, `GEMINI_API_KEY`
  - Optional GitHub **Variables**: `EC2_USER` (defaults to `ubuntu`), `GEMINI_MODEL` (defaults to `gemini-3.5-flash-lite`)
