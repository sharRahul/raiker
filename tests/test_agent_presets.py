"""06 §5 — project agent presets: named, versioned, project-bound, granting nothing."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.storage.sqlite import SQLiteStore


@pytest.fixture()
def env(tmp_path: Path, offline_default_model: None) -> tuple[Path, TestClient, str]:
    (tmp_path / "config").mkdir(exist_ok=True)
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    store = SQLiteStore(tmp_path)
    owner = next(p for p in store.list_principals() if p["principal_type"] == "human")["principal_id"]
    user_id = store.principal_user_id(owner)
    store.create_project("proj_a", "Alpha", "alpha", owner_user_id=user_id)
    store.create_project("proj_b", "Beta", "beta", owner_user_id=user_id)
    store.create_session("sess_a", str(tmp_path), user_id=user_id, project_id="proj_a")
    store.create_session("sess_b", str(tmp_path), user_id=user_id, project_id="proj_b")
    client = TestClient(create_app(tmp_path))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    persona = client.post("/api/personas", json={"name": "Reporter", "instructions": "Write short reports.", "tool_ceiling": []})
    assert persona.status_code == 201, persona.text
    return tmp_path, client, persona.json()["persona_id"]


def test_a_preset_is_versioned_and_listed_by_its_latest_version(env: tuple[Path, TestClient, str]) -> None:
    _ws, client, persona_id = env
    made = client.post("/api/projects/proj_a/presets", json={"name": "Reporting", "persona_id": persona_id})
    assert made.status_code == 201, made.text
    assert made.json()["version"] == 1
    edited = client.put(f"/api/presets/{made.json()['preset_id']}", json={"name": "Weekly reporting", "persona_id": persona_id})
    assert edited.json()["version"] == 2
    listed = client.get("/api/projects/proj_a/presets").json()["presets"]
    assert [(p["name"], p["version"]) for p in listed] == [("Weekly reporting", 2)]
    assert client.get("/api/projects/proj_b/presets").json()["presets"] == []
    # No tool, grant or scope field exists to set.
    assert client.post("/api/projects/proj_a/presets", json={"name": "x", "persona_id": persona_id, "tools": ["shell"]}).status_code == 422


def test_a_conversation_records_the_version_and_its_turns_use_it(env: tuple[Path, TestClient, str]) -> None:
    ws, client, persona_id = env
    preset = client.post("/api/projects/proj_a/presets", json={"name": "Reporting", "persona_id": persona_id}).json()
    switched = client.put("/api/sessions/sess_a/preset", json={"preset_id": preset["preset_id"]})
    assert switched.status_code == 200, switched.text
    session = SQLiteStore(ws).load_session("sess_a")
    assert session is not None and (session["preset_id"], session["preset_version"]) == (preset["preset_id"], 1)
    # Editing later does not move this conversation to the new version.
    client.put(f"/api/presets/{preset['preset_id']}", json={"name": "Changed", "persona_id": persona_id})
    session = SQLiteStore(ws).load_session("sess_a")
    assert session is not None and session["preset_version"] == 1

    client.post("/api/prompts", json={"text": "status?", "session_id": "sess_a"})
    rows = SQLiteStore(ws)._rows("SELECT persona_id FROM turn_personas WHERE session_id = 'sess_a'")
    assert [r["persona_id"] for r in rows] == [persona_id]

    # Clearing it is explicit and affects the next turn.
    assert client.put("/api/sessions/sess_a/preset", json={"preset_id": None}).json()["preset"] is None
    client.post("/api/prompts", json={"text": "again?", "session_id": "sess_a"})
    rows = SQLiteStore(ws)._rows("SELECT persona_id FROM turn_personas WHERE session_id = 'sess_a'")
    assert len(rows) == 1


def test_a_preset_cannot_be_used_outside_its_project(env: tuple[Path, TestClient, str]) -> None:
    _ws, client, persona_id = env
    preset = client.post("/api/projects/proj_a/presets", json={"name": "Reporting", "persona_id": persona_id}).json()
    refused = client.put("/api/sessions/sess_b/preset", json={"preset_id": preset["preset_id"]})
    assert refused.status_code == 409 and "preset_outside_project" in refused.text


def test_a_preset_keeps_no_capability_of_its_own(env: tuple[Path, TestClient, str]) -> None:
    ws, client, persona_id = env
    store = SQLiteStore(ws)
    grants = store.list_standing_grants()
    preset = client.post("/api/projects/proj_a/presets", json={"name": "Reporting", "persona_id": persona_id}).json()
    client.put("/api/sessions/sess_a/preset", json={"preset_id": preset["preset_id"]})
    assert store.list_standing_grants() == grants
    assert set(preset) == {"preset_id", "version", "project_id", "name", "persona_id", "model_profile", "model", "created_at"}
