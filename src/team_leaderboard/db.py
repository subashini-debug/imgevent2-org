"""Persistence (SQLite and optional Postgres) and leaderboard ranking logic."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_team_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValueError("Team name cannot be empty.")
    if len(cleaned) > 80:
        raise ValueError("Team name must be 80 characters or fewer.")
    return cleaned


def _clean_members(members: str) -> str:
    cleaned = " ".join(members.split())
    if len(cleaned) > 160:
        raise ValueError("Members field must be 160 characters or fewer.")
    return cleaned


def _clean_note(note: str) -> str:
    return " ".join(note.split())[:200]


def _clean_event_title(title: str) -> str:
    cleaned = " ".join(title.split())
    if not cleaned:
        raise ValueError("Event title cannot be empty.")
    return cleaned


class TeamAlreadyExistsError(ValueError):
    """Raised when registering a team name that already exists."""


class TeamNotFoundError(LookupError):
    """Raised when referencing a team ID that does not exist."""


@dataclass(slots=True)
class TeamRecord:
    id: int
    name: str
    members: str
    score: float
    note: str
    created_at: str
    updated_at: str
    rank: int = 0

    def to_dict(self) -> dict[str, object]:
        display_score: int | float = (
            int(self.score) if float(self.score).is_integer() else round(self.score, 2)
        )
        return {
            "id": self.id,
            "name": self.name,
            "members": self.members,
            "score": display_score,
            "note": self.note,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "rank": self.rank,
        }


def _row_to_team(row: Mapping[str, Any]) -> TeamRecord:
    return TeamRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        members=str(row["members"]),
        score=float(row["score"]),
        note=str(row["note"]),
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _assign_ranks(rows: list[Mapping[str, Any]]) -> list[TeamRecord]:
    ranked: list[TeamRecord] = []
    last_score: float | None = None
    current_rank = 0
    for index, row in enumerate(rows, start=1):
        team = _row_to_team(row)
        if last_score is None or team.score != last_score:
            current_rank = index
            last_score = team.score
        team.rank = current_rank
        ranked.append(team)
    return ranked


class _BaseStore:
    """Shared high-level state snapshot helper."""

    def get_event_title(self) -> str:
        raise NotImplementedError

    def list_teams(self) -> list[TeamRecord]:
        raise NotImplementedError

    def get_leaderboard(self) -> list[TeamRecord]:
        raise NotImplementedError

    def get_state_snapshot(self) -> dict[str, object]:
        leaderboard = [team.to_dict() for team in self.get_leaderboard()]
        teams = [team.to_dict() for team in self.list_teams()]
        return {
            "event_title": self.get_event_title(),
            "team_count": len(teams),
            "teams": teams,
            "leaderboard": leaderboard,
            "updated_at": _utc_now_iso(),
        }


class LeaderboardStore(_BaseStore):
    """Thread-safe SQLite store for teams, scores, and event settings."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS teams (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    name_normalized TEXT NOT NULL UNIQUE,
                    members TEXT NOT NULL DEFAULT '',
                    score REAL NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES ('event_title', 'Live Event Leaderboard')"
            )

    def get_event_title(self) -> str:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = 'event_title'"
            ).fetchone()
            return str(row["value"]) if row else "Live Event Leaderboard"

    def set_event_title(self, title: str) -> str:
        cleaned = _clean_event_title(title)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES ('event_title', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (cleaned,),
            )
        return cleaned

    def register_team(self, name: str, members: str = "") -> TeamRecord:
        cleaned_name = _clean_team_name(name)
        cleaned_members = _clean_members(members)
        normalized = cleaned_name.casefold()
        now = _utc_now_iso()

        with self._connect() as conn:
            try:
                cursor = conn.execute(
                    """
                    INSERT INTO teams (name, name_normalized, members, score, note, created_at, updated_at)
                    VALUES (?, ?, ?, 0, '', ?, ?)
                    """,
                    (cleaned_name, normalized, cleaned_members, now, now),
                )
            except sqlite3.IntegrityError as exc:
                raise TeamAlreadyExistsError(
                    f"Team '{cleaned_name}' is already registered."
                ) from exc
            row = conn.execute(
                "SELECT * FROM teams WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            return _row_to_team(row)

    def update_score(
        self,
        team_id: int,
        *,
        score: float | None = None,
        delta: float | None = None,
        note: str | None = None,
    ) -> TeamRecord:
        if score is None and delta is None and note is None:
            raise ValueError("Provide a score, delta, or note to update.")

        now = _utc_now_iso()
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM teams WHERE id = ?", (team_id,)
            ).fetchone()
            if row is None:
                raise TeamNotFoundError(f"Team with id {team_id} was not found.")

            new_score = float(row["score"])
            if score is not None:
                new_score = float(score)
            elif delta is not None:
                new_score = new_score + float(delta)

            new_note = _clean_note(note) if note is not None else str(row["note"])

            conn.execute(
                """
                UPDATE teams
                SET score = ?, note = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_score, new_note, now, team_id),
            )
            updated = conn.execute(
                "SELECT * FROM teams WHERE id = ?", (team_id,)
            ).fetchone()
            return _row_to_team(updated)

    def bulk_update_scores(self, updates: list[dict[str, object]]) -> list[TeamRecord]:
        now = _utc_now_iso()
        updated_records: list[TeamRecord] = []
        with self._connect() as conn:
            for item in updates:
                team_id = int(item["team_id"])
                row = conn.execute(
                    "SELECT * FROM teams WHERE id = ?", (team_id,)
                ).fetchone()
                if row is None:
                    raise TeamNotFoundError(f"Team with id {team_id} was not found.")

                new_score = (
                    float(item["score"])
                    if item.get("score") is not None
                    else float(row["score"])
                )
                new_note = (
                    _clean_note(str(item["note"]))
                    if item.get("note") is not None
                    else str(row["note"])
                )
                conn.execute(
                    """
                    UPDATE teams
                    SET score = ?, note = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (new_score, new_note, now, team_id),
                )
                refreshed = conn.execute(
                    "SELECT * FROM teams WHERE id = ?", (team_id,)
                ).fetchone()
                updated_records.append(_row_to_team(refreshed))
        return updated_records

    def delete_team(self, team_id: int) -> None:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM teams WHERE id = ?", (team_id,))
            if cursor.rowcount == 0:
                raise TeamNotFoundError(f"Team with id {team_id} was not found.")

    def reset(self, *, clear_teams: bool = False) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            if clear_teams:
                conn.execute("DELETE FROM teams")
            else:
                conn.execute(
                    "UPDATE teams SET score = 0, note = '', updated_at = ?",
                    (now,),
                )

    def list_teams(self) -> list[TeamRecord]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM teams ORDER BY id ASC").fetchall()
        return [_row_to_team(row) for row in rows]

    def get_leaderboard(self) -> list[TeamRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM teams
                ORDER BY score DESC, created_at ASC, name_normalized ASC
                """
            ).fetchall()
        return _assign_ranks(rows)


class PostgresStore(_BaseStore):
    """PostgreSQL store for persistent serverless deployments (DATABASE_URL / POSTGRES_URL)."""

    def __init__(self, dsn: str) -> None:
        import psycopg2
        import psycopg2.extras

        self._psycopg2 = psycopg2
        self._extras = psycopg2.extras
        self.dsn = dsn
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[Any]:
        conn = self._psycopg2.connect(self.dsn)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS teams (
                        id SERIAL PRIMARY KEY,
                        name TEXT NOT NULL,
                        name_normalized TEXT NOT NULL UNIQUE,
                        members TEXT NOT NULL DEFAULT '',
                        score DOUBLE PRECISION NOT NULL DEFAULT 0,
                        note TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS settings (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );

                    INSERT INTO settings (key, value)
                    VALUES ('event_title', 'Live Event Leaderboard')
                    ON CONFLICT (key) DO NOTHING;
                    """
                )

    def get_event_title(self) -> str:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                cur.execute("SELECT value FROM settings WHERE key = 'event_title'")
                row = cur.fetchone()
                return str(row["value"]) if row else "Live Event Leaderboard"

    def set_event_title(self, title: str) -> str:
        cleaned = _clean_event_title(title)
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO settings (key, value) VALUES ('event_title', %s)
                    ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
                    """,
                    (cleaned,),
                )
        return cleaned

    def register_team(self, name: str, members: str = "") -> TeamRecord:
        cleaned_name = _clean_team_name(name)
        cleaned_members = _clean_members(members)
        normalized = cleaned_name.casefold()
        now = _utc_now_iso()

        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                try:
                    cur.execute(
                        """
                        INSERT INTO teams (name, name_normalized, members, score, note, created_at, updated_at)
                        VALUES (%s, %s, %s, 0, '', %s, %s)
                        RETURNING *
                        """,
                        (cleaned_name, normalized, cleaned_members, now, now),
                    )
                except self._psycopg2.IntegrityError as exc:
                    raise TeamAlreadyExistsError(
                        f"Team '{cleaned_name}' is already registered."
                    ) from exc
                row = cur.fetchone()
                return _row_to_team(row)

    def update_score(
        self,
        team_id: int,
        *,
        score: float | None = None,
        delta: float | None = None,
        note: str | None = None,
    ) -> TeamRecord:
        if score is None and delta is None and note is None:
            raise ValueError("Provide a score, delta, or note to update.")

        now = _utc_now_iso()
        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                cur.execute("SELECT * FROM teams WHERE id = %s", (team_id,))
                row = cur.fetchone()
                if row is None:
                    raise TeamNotFoundError(f"Team with id {team_id} was not found.")

                new_score = float(row["score"])
                if score is not None:
                    new_score = float(score)
                elif delta is not None:
                    new_score = new_score + float(delta)

                new_note = _clean_note(note) if note is not None else str(row["note"])

                cur.execute(
                    """
                    UPDATE teams
                    SET score = %s, note = %s, updated_at = %s
                    WHERE id = %s
                    RETURNING *
                    """,
                    (new_score, new_note, now, team_id),
                )
                return _row_to_team(cur.fetchone())

    def bulk_update_scores(self, updates: list[dict[str, object]]) -> list[TeamRecord]:
        now = _utc_now_iso()
        updated_records: list[TeamRecord] = []
        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                for item in updates:
                    team_id = int(item["team_id"])
                    cur.execute("SELECT * FROM teams WHERE id = %s", (team_id,))
                    row = cur.fetchone()
                    if row is None:
                        raise TeamNotFoundError(
                            f"Team with id {team_id} was not found."
                        )

                    new_score = (
                        float(item["score"])
                        if item.get("score") is not None
                        else float(row["score"])
                    )
                    new_note = (
                        _clean_note(str(item["note"]))
                        if item.get("note") is not None
                        else str(row["note"])
                    )
                    cur.execute(
                        """
                        UPDATE teams
                        SET score = %s, note = %s, updated_at = %s
                        WHERE id = %s
                        RETURNING *
                        """,
                        (new_score, new_note, now, team_id),
                    )
                    updated_records.append(_row_to_team(cur.fetchone()))
        return updated_records

    def delete_team(self, team_id: int) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM teams WHERE id = %s", (team_id,))
                if cur.rowcount == 0:
                    raise TeamNotFoundError(f"Team with id {team_id} was not found.")

    def reset(self, *, clear_teams: bool = False) -> None:
        now = _utc_now_iso()
        with self._connect() as conn:
            with conn.cursor() as cur:
                if clear_teams:
                    cur.execute("DELETE FROM teams")
                else:
                    cur.execute(
                        "UPDATE teams SET score = 0, note = '', updated_at = %s",
                        (now,),
                    )

    def list_teams(self) -> list[TeamRecord]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                cur.execute("SELECT * FROM teams ORDER BY id ASC")
                return [_row_to_team(row) for row in cur.fetchall()]

    def get_leaderboard(self) -> list[TeamRecord]:
        with self._connect() as conn:
            with conn.cursor(cursor_factory=self._extras.RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT * FROM teams
                    ORDER BY score DESC, created_at ASC, name_normalized ASC
                    """
                )
                return _assign_ranks(cur.fetchall())
