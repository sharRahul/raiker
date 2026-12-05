"""ADR-0005 — composer personas."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.contract_cases.base import Call, Cases

_BODY = {
    "name": "Copywriter",
    "description": "Warm, short copy.",
    "instructions": "Write in short, warm sentences.",
    "tool_ceiling": ["web"],
}


def _made(client: TestClient, h: dict[str, str]) -> str:
    response = client.post("/api/personas", json=_BODY, headers=h)
    assert response.status_code == 201, response.text
    return str(response.json()["persona_id"])


def _list(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _made(client, h)
    return "/api/personas"


def _create(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return "/api/personas", _BODY


def _update(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return f"/api/personas/{_made(client, h)}", {**_BODY, "tool_ceiling": None}


def _delete(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return f"/api/personas/{_made(client, h)}"


def _project_session(ws: Path) -> None:
    """06 §5 — one project with one conversation in it."""
    from raiker.storage.sqlite import SQLiteStore

    store = SQLiteStore(ws)
    owner = next(p for p in store.list_principals() if p["principal_type"] == "human")["principal_id"]
    user_id = store.principal_user_id(owner)
    if store.load_project("proj_pre", user_id) is None:
        store.create_project("proj_pre", "Presets", "presets", owner_user_id=user_id)
        store.create_session("sess_pre", str(ws), user_id=user_id, project_id="proj_pre")


def _preset(ws: Path, client: TestClient, h: dict[str, str]) -> str:
    _project_session(ws)
    made = client.post("/api/projects/proj_pre/presets", json={"name": "Reporting", "persona_id": _made(client, h)}, headers=h)
    assert made.status_code == 201, made.text
    return str(made.json()["preset_id"])


def _preset_list(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _preset(ws, client, h)
    return "/api/projects/proj_pre/presets"


def _preset_create(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _project_session(ws)
    return "/api/projects/proj_pre/presets", {"name": "Reporting", "persona_id": _made(client, h)}


def _preset_update(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    preset_id = _preset(ws, client, h)
    return f"/api/presets/{preset_id}", {"name": "Weekly", "model_profile": "anthropic-hosted", "model": "claude-haiku-5-5"}


def _session_preset(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return "/api/sessions/sess_pre/preset", {"preset_id": _preset(ws, client, h)}


CASES: Cases = {
    ("GET", "/api/projects/{project_id}/presets"): _preset_list,
    ("POST", "/api/projects/{project_id}/presets"): _preset_create,
    ("PUT", "/api/presets/{preset_id}"): _preset_update,
    ("PUT", "/api/sessions/{session_id}/preset"): _session_preset,
    ("GET", "/api/personas"): _list,
    ("POST", "/api/personas"): _create,
    ("PUT", "/api/personas/{persona_id}"): _update,
    ("DELETE", "/api/personas/{persona_id}"): _delete,
}
