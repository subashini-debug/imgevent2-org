# Team Leaderboard Web Service

A web application built with **FastAPI** and **SQLite** where:
1. **Participants** enter their team names (`/`).
2. **Organizers** open the scoring console (`/organizer`) to assign or adjust scores for every team.
3. **Everyone** can view the live, tie-aware **Leaderboard** (`/leaderboard`), which updates in real time via Server-Sent Events (SSE).

## Quick Start

From `C:\Users\acer\.gemini\antigravity\scratch\team_leaderboard`:

```powershell
$env:PYTHONPATH = "src"
uvicorn team_leaderboard.app:app --host 127.0.0.1 --port 8000 --reload
```

Then open:
- **Enter Team:** http://127.0.0.1:8000/
- **Organizer Console:** http://127.0.0.1:8000/organizer
- **Live Leaderboard:** http://127.0.0.1:8000/leaderboard

### Optional Configuration

- `DATABASE_PATH` — path to the SQLite database file (default: `./data/leaderboard.db`).
- `ORGANIZER_PIN` — optional PIN required via the Organizer PIN field (`X-Organizer-Pin` header) for scoring, settings updates, and resets. Leave unset for open organizer access.

## API Endpoints

- `GET /api/health` — health check
- `GET /api/state` — current event title, teams, and ranked leaderboard
- `GET /api/events` — SSE stream notifying clients on changes
- `POST /api/teams` — register a new team (`{ "name": "...", "members": "..." }`)
- `PATCH /api/teams/{team_id}/score` — set `score`, apply `delta`, or update `note`
- `POST /api/scores/bulk` — save multiple team scores at once
- `DELETE /api/teams/{team_id}` — remove a team
- `PATCH /api/settings` — update `event_title`
- `POST /api/reset` — reset scores (`{ "clear_teams": false }`) or clear all teams (`{ "clear_teams": true }`)

## Running Tests

```powershell
pytest
```
