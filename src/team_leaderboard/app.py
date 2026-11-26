"""FastAPI application for team registration, organizer scoring, and leaderboard."""

from __future__ import annotations

import hmac
import os
import tempfile
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from .db import (
    LeaderboardStore,
    PostgresStore,
    TeamAlreadyExistsError,
    TeamNotFoundError,
)
from .events import EventBroker

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = Path.cwd() / "data" / "leaderboard.db"


class TeamCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    members: str = Field(default="", max_length=160)


class ScoreUpdateRequest(BaseModel):
    score: float | None = None
    delta: float | None = None
    note: str | None = Field(default=None, max_length=200)


class BulkScoreItem(BaseModel):
    team_id: int
    score: float | None = None
    note: str | None = Field(default=None, max_length=200)


class BulkScoreRequest(BaseModel):
    updates: list[BulkScoreItem] = Field(..., min_length=1)


class SettingsUpdateRequest(BaseModel):
    event_title: str = Field(..., min_length=1, max_length=120)


class ResetRequest(BaseModel):
    clear_teams: bool = False


def create_app(
    db_path: str | Path | None = None,
    organizer_pin: str | None = None,
) -> FastAPI:
    """Create and configure the Team Leaderboard FastAPI application."""
    configured_pin = (
        organizer_pin
        if organizer_pin is not None
        else os.getenv("ORGANIZER_PIN", "")
    ).strip()

    postgres_dsn = (
        os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or ""
    ).strip()
    if db_path is not None:
        store: LeaderboardStore | PostgresStore = LeaderboardStore(Path(db_path))
    elif postgres_dsn:
        store = PostgresStore(postgres_dsn)
    else:
        env_db_path = os.getenv("DATABASE_PATH")
        if env_db_path:
            resolved_db = Path(env_db_path)
        elif os.getenv("VERCEL"):
            resolved_db = Path(tempfile.gettempdir()) / "leaderboard.db"
        else:
            resolved_db = DEFAULT_DB_PATH
        store = LeaderboardStore(resolved_db)

    broker = EventBroker()
    templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

    app = FastAPI(
        title="Team Leaderboard Service",
        version="0.1.0",
        description="Team registration, organizer scoring console, and live leaderboard.",
    )
    app.state.store = store
    app.state.broker = broker
    app.state.organizer_pin = configured_pin

    app.mount(
        "/static",
        StaticFiles(directory=str(BASE_DIR / "static")),
        name="static",
    )

    def require_organizer(
        x_organizer_pin: Annotated[str | None, Header()] = None,
    ) -> None:
        if not configured_pin:
            return
        provided = (x_organizer_pin or "").strip()
        if not hmac.compare_digest(provided, configured_pin):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid organizer PIN required.",
            )

    @app.get("/", response_class=HTMLResponse)
    async def participant_page(request: Request) -> HTMLResponse:
        snapshot = store.get_state_snapshot()
        return templates.TemplateResponse(
            request,
            "index.html",
            {
                "active_tab": "register",
                "event_title": snapshot["event_title"],
                "initial_state": snapshot,
            },
        )

    @app.get("/organizer", response_class=HTMLResponse)
    async def organizer_page(request: Request) -> HTMLResponse:
        snapshot = store.get_state_snapshot()
        return templates.TemplateResponse(
            request,
            "organizer.html",
            {
                "active_tab": "organizer",
                "event_title": snapshot["event_title"],
                "initial_state": snapshot,
                "pin_required": bool(configured_pin),
            },
        )

    @app.get("/leaderboard", response_class=HTMLResponse)
    async def leaderboard_page(request: Request) -> HTMLResponse:
        snapshot = store.get_state_snapshot()
        return templates.TemplateResponse(
            request,
            "leaderboard.html",
            {
                "active_tab": "leaderboard",
                "event_title": snapshot["event_title"],
                "initial_state": snapshot,
            },
        )

    @app.get("/api/health")
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/state")
    async def get_state() -> dict[str, object]:
        return store.get_state_snapshot()

    @app.get("/api/events")
    async def stream_events() -> StreamingResponse:
        return StreamingResponse(
            broker.stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
            },
        )

    @app.post("/api/teams", status_code=status.HTTP_201_CREATED)
    async def create_team(payload: TeamCreateRequest) -> dict[str, object]:
        try:
            team = store.register_team(payload.name, payload.members)
        except TeamAlreadyExistsError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

        broker.publish("state_changed")
        return {"team": team.to_dict(), "state": store.get_state_snapshot()}

    @app.patch(
        "/api/teams/{team_id}/score",
        dependencies=[Depends(require_organizer)],
    )
    async def update_team_score(
        team_id: int, payload: ScoreUpdateRequest
    ) -> dict[str, object]:
        try:
            team = store.update_score(
                team_id,
                score=payload.score,
                delta=payload.delta,
                note=payload.note,
            )
        except TeamNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

        broker.publish("state_changed")
        return {"team": team.to_dict(), "state": store.get_state_snapshot()}

    @app.post(
        "/api/scores/bulk",
        dependencies=[Depends(require_organizer)],
    )
    async def bulk_update_scores(payload: BulkScoreRequest) -> dict[str, object]:
        try:
            teams = store.bulk_update_scores(
                [item.model_dump() for item in payload.updates]
            )
        except TeamNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

        broker.publish("state_changed")
        return {
            "updated": [team.to_dict() for team in teams],
            "state": store.get_state_snapshot(),
        }

    @app.delete(
        "/api/teams/{team_id}",
        dependencies=[Depends(require_organizer)],
    )
    async def delete_team(team_id: int) -> dict[str, object]:
        try:
            store.delete_team(team_id)
        except TeamNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
            ) from exc

        broker.publish("state_changed")
        return {"deleted_id": team_id, "state": store.get_state_snapshot()}

    @app.patch(
        "/api/settings",
        dependencies=[Depends(require_organizer)],
    )
    async def update_settings(payload: SettingsUpdateRequest) -> dict[str, object]:
        try:
            title = store.set_event_title(payload.event_title)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
            ) from exc

        broker.publish("state_changed")
        return {"event_title": title, "state": store.get_state_snapshot()}

    @app.post(
        "/api/reset",
        dependencies=[Depends(require_organizer)],
    )
    async def reset_event(payload: ResetRequest) -> dict[str, object]:
        store.reset(clear_teams=payload.clear_teams)
        broker.publish("state_changed")
        return {"state": store.get_state_snapshot()}

    return app


app = create_app()
