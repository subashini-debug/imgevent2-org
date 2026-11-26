"""Tests for the Team Leaderboard web service."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from team_leaderboard.app import create_app


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    app = create_app(db_path=tmp_path / "test_leaderboard.db")
    return TestClient(app)


def test_pages_render_for_participants_organizer_and_leaderboard(
    client: TestClient,
) -> None:
    for path, expected_text in [
        ("/", "Enter Your Team Name"),
        ("/organizer", "Score Teams &amp; Manage Event"),
        ("/leaderboard", "Full Rankings"),
    ]:
        response = client.get(path)
        assert response.status_code == 200
        assert expected_text in response.text


def test_team_registration_and_duplicate_rejection(client: TestClient) -> None:
    res = client.post(
        "/api/teams",
        json={"name": "  Quantum   Foxes ", "members": "Maya, Liam"},
    )
    assert res.status_code == 201
    payload = res.json()
    assert payload["team"]["name"] == "Quantum Foxes"
    assert payload["team"]["members"] == "Maya, Liam"
    assert payload["team"]["score"] == 0

    dup = client.post(
        "/api/teams",
        json={"name": "quantum foxes"},
    )
    assert dup.status_code == 409

    empty = client.post("/api/teams", json={"name": "   "})
    assert empty.status_code == 422


def test_organizer_scoring_and_tie_aware_leaderboard_ordering(
    client: TestClient,
) -> None:
    alpha = client.post("/api/teams", json={"name": "Alpha"}).json()["team"]
    beta = client.post("/api/teams", json={"name": "Beta"}).json()["team"]
    gamma = client.post("/api/teams", json={"name": "Gamma"}).json()["team"]
    delta = client.post("/api/teams", json={"name": "Delta"}).json()["team"]

    # Direct score + note
    res_beta = client.patch(
        f"/api/teams/{beta['id']}/score",
        json={"score": 95, "note": "Best pitch"},
    )
    assert res_beta.status_code == 200
    assert res_beta.json()["team"]["score"] == 95
    assert res_beta.json()["team"]["note"] == "Best pitch"

    # Incremental delta updates
    res_alpha = client.patch(
        f"/api/teams/{alpha['id']}/score",
        json={"delta": 80},
    )
    assert res_alpha.status_code == 200
    res_gamma = client.patch(
        f"/api/teams/{gamma['id']}/score",
        json={"score": 80},
    )
    assert res_gamma.status_code == 200

    # Bulk update for Delta
    bulk = client.post(
        "/api/scores/bulk",
        json={"updates": [{"team_id": delta["id"], "score": 62.5, "note": "Round 1"}]},
    )
    assert bulk.status_code == 200

    leaderboard = client.get("/api/state").json()["leaderboard"]
    assert [(row["name"], row["score"], row["rank"]) for row in leaderboard] == [
        ("Beta", 95, 1),
        ("Alpha", 80, 2),
        ("Gamma", 80, 2),
        ("Delta", 62.5, 4),
    ]


def test_organizer_settings_delete_and_reset(client: TestClient) -> None:
    t1 = client.post("/api/teams", json={"name": "Comets"}).json()["team"]
    t2 = client.post("/api/teams", json={"name": "Meteors"}).json()["team"]

    client.patch(f"/api/teams/{t1['id']}/score", json={"score": 40})
    client.patch("/api/settings", json={"event_title": "Hackathon Finals"})

    state = client.get("/api/state").json()
    assert state["event_title"] == "Hackathon Finals"

    # Reset scores keeps teams
    reset_scores = client.post("/api/reset", json={"clear_teams": False}).json()["state"]
    assert reset_scores["team_count"] == 2
    assert all(team["score"] == 0 for team in reset_scores["teams"])

    # Delete a team
    del_res = client.delete(f"/api/teams/{t2['id']}")
    assert del_res.status_code == 200
    assert del_res.json()["state"]["team_count"] == 1

    # Clear all teams
    cleared = client.post("/api/reset", json={"clear_teams": True}).json()["state"]
    assert cleared["team_count"] == 0


def test_optional_organizer_pin_enforcement(tmp_path: Path) -> None:
    app = create_app(db_path=tmp_path / "pin_test.db", organizer_pin="2468")
    pin_client = TestClient(app)

    # Participants can still register without the PIN
    team = pin_client.post("/api/teams", json={"name": "Rockets"}).json()["team"]

    # Organizer endpoints reject missing or wrong PIN
    unauth = pin_client.patch(f"/api/teams/{team['id']}/score", json={"score": 10})
    assert unauth.status_code == 401

    wrong = pin_client.patch(
        f"/api/teams/{team['id']}/score",
        json={"score": 10},
        headers={"X-Organizer-Pin": "0000"},
    )
    assert wrong.status_code == 401

    # Valid PIN succeeds
    ok = pin_client.patch(
        f"/api/teams/{team['id']}/score",
        json={"score": 10},
        headers={"X-Organizer-Pin": "2468"},
    )
    assert ok.status_code == 200
    assert ok.json()["team"]["score"] == 10


def test_vercel_env_uses_writable_temp_sqlite_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import tempfile

    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("POSTGRES_URL", raising=False)
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    vercel_app = create_app()
    assert vercel_app.state.store.db_path == tmp_path / "leaderboard.db"
    vercel_client = TestClient(vercel_app)
    assert vercel_client.get("/api/health").status_code == 200
