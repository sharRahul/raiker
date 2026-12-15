"""NOTES_PLAN — approving the agent's note_write writes the note; denying writes nothing."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.api.sessions import ApiSessionStore
from raiker.approvals.execution import executable_capability
from raiker.cli.principal_resolver import bootstrap_owner
from tests.test_bug_62_task_approval_executes import _pending, _resolve


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    return ws


@pytest.fixture
def client(workspace: Path) -> TestClient:
    return TestClient(create_app(workspace))


@pytest.fixture
def headers(workspace: Path) -> dict[str, str]:
    raw, _ = ApiSessionStore(workspace).create_session("principal_owner")
    return {"Authorization": f"Bearer {raw}"}


def _written(root: Path, name: str) -> list[Path]:
    return [p for p in root.rglob(name) if ".trash" not in p.parts]


def test_note_write_maps_onto_its_own_capability() -> None:
    assert executable_capability("note_write") == "note_write_execution"


def test_approving_note_write_creates_the_note(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    _pending(
        workspace,
        tool_name="note_write",
        arguments={"note": "Ideas.md", "content": "first idea", "mode": "create"},
    )
    resp = _resolve(client, headers, "appr_1")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executes_action"] is True
    assert body["execution"]["capability"] == "note_write_execution"
    assert "first idea" not in str(body["execution"].get("artifacts", ""))
    files = _written(workspace, "Ideas.md")
    assert len(files) == 1
    assert files[0].read_text(encoding="utf-8") == "first idea"


def test_denying_note_write_writes_nothing(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    _pending(
        workspace,
        tool_name="note_write",
        arguments={"note": "Ideas.md", "content": "nope", "mode": "create"},
    )
    resp = _resolve(client, headers, "appr_1", approve=False)
    assert resp.status_code == 200, resp.text
    assert _written(workspace, "Ideas.md") == []
