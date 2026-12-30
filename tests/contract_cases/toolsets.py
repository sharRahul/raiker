"""Named toolsets."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.contract_cases.base import Call, Cases

_BODY = {"name": "Read only", "description": "Looks, never touches.", "tools": ["read_file", "web_search"]}


def _made(client: TestClient, h: dict[str, str]) -> str:
    response = client.post("/api/toolsets", json=_BODY, headers=h)
    assert response.status_code == 201, response.text
    return str(response.json()["toolset_id"])


def _list(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _made(client, h)
    return "/api/toolsets"


def _create(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return "/api/toolsets", _BODY


def _update(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return f"/api/toolsets/{_made(client, h)}", {**_BODY, "tools": ["read_file"]}


def _delete(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    return f"/api/toolsets/{_made(client, h)}"


CASES: Cases = {
    ("GET", "/api/toolsets"): _list,
    ("POST", "/api/toolsets"): _create,
    ("PUT", "/api/toolsets/{toolset_id}"): _update,
    ("DELETE", "/api/toolsets/{toolset_id}"): _delete,
}
