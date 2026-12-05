"""06 §2 — Save as a skill: drafted from a settled turn, published only on approval."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.storage.sqlite import SQLiteStore
from tests.factories import tool_action


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir(exist_ok=True)
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    return tmp_path


@pytest.fixture()
def client(workspace: Path) -> TestClient:
    client = TestClient(create_app(workspace))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


def _turn(workspace: Path, *, session_id: str = "sess_a", turn_id: str = "turn_a",
          prompt: str = "Write the weekly status report from closed issues",
          summary: str = "Grouped issues by label, then wrote three short sections.",
          status: str = "completed", incognito: bool = False) -> tuple[str, str]:
    store = SQLiteStore(workspace)
    owner = next(p for p in store.list_principals() if p["principal_type"] == "human")["principal_id"]
    user_id = store.principal_user_id(owner)
    if store.load_session(session_id) is None:
        store.create_session(session_id, str(workspace), user_id=user_id)
    if incognito:
        store.set_session_incognito(session_id, True, user_id or "")
    store.insert_turn(session_id, turn_id, prompt)
    store.insert_tool_action(
        tool_action("read_file", {"path": "issues.md"}, risk_level="low", requires_approval=False),
        session_id, turn_id, "executed",
    )
    if status != "running":
        store.complete_turn(turn_id, status, summary)
    return session_id, turn_id


def _draft(client: TestClient, session_id: str, turn_id: str) -> dict[str, object]:
    made = client.post(f"/api/sessions/{session_id}/turns/{turn_id}/skill-draft")
    assert made.status_code == 200, made.text
    return made.json()["draft"]


def test_a_draft_waits_and_installs_nothing(client: TestClient, workspace: Path) -> None:
    before = {s["name"] for s in client.get("/api/skills").json()["skills"]}
    draft = _draft(client, *_turn(workspace))
    assert draft["status"] == "proposed"
    assert draft["suggested_tools"] == ["read_file"]
    assert "grants no tool" in str(draft["body"])
    assert {s["name"] for s in client.get("/api/skills").json()["skills"]} == before
    assert [d["candidate_id"] for d in client.get("/api/skill-drafts").json()["drafts"]] == [draft["candidate_id"]]
    # Asking again for the same turn hands back the same draft.
    assert _draft(client, "sess_a", "turn_a")["candidate_id"] == draft["candidate_id"]


def test_approval_publishes_the_edited_skill_and_changes_no_permission(client: TestClient, workspace: Path) -> None:
    store = SQLiteStore(workspace)
    grants = store.list_standing_grants()
    draft = _draft(client, *_turn(workspace))
    decided = client.post(
        f"/api/skill-drafts/{draft['candidate_id']}/decision",
        json={"decision": "approved", "name": "weekly-report", "body": "## Steps\nGroup closed issues by label."},
    )
    assert decided.status_code == 200, decided.text
    assert decided.json()["status"] == "published"
    skill = next(s for s in client.get("/api/skills").json()["skills"] if s["name"] == "weekly-report")
    assert skill["skill_id"] == decided.json()["skill_id"]
    assert store.list_standing_grants() == grants
    assert client.get("/api/skill-drafts").json()["drafts"] == []
    # Decided once.
    again = client.post(f"/api/skill-drafts/{draft['candidate_id']}/decision", json={"decision": "approved"})
    assert again.status_code == 409


def test_a_rejected_draft_is_never_installed(client: TestClient, workspace: Path) -> None:
    draft = _draft(client, *_turn(workspace))
    rejected = client.post(f"/api/skill-drafts/{draft['candidate_id']}/decision", json={"decision": "rejected"})
    assert rejected.status_code == 200 and rejected.json()["status"] == "rejected"
    assert all(s["name"] != draft["name"] for s in client.get("/api/skills").json()["skills"])
    assert client.get("/api/skill-drafts").json()["drafts"] == []


def test_incognito_unsettled_and_secret_turns_cannot_be_drafted(client: TestClient, workspace: Path) -> None:
    sid, tid = _turn(workspace, session_id="sess_i", turn_id="turn_i", incognito=True)
    assert client.post(f"/api/sessions/{sid}/turns/{tid}/skill-draft").status_code == 409
    sid, tid = _turn(workspace, session_id="sess_r", turn_id="turn_r", status="running")
    assert "turn_not_settled" in client.post(f"/api/sessions/{sid}/turns/{tid}/skill-draft").text
    sid, tid = _turn(workspace, session_id="sess_s", turn_id="turn_s", prompt="Use api_key=ABCDEF1234567890abcdef to fetch")
    assert client.post(f"/api/sessions/{sid}/turns/{tid}/skill-draft").status_code == 422
    assert client.post("/api/sessions/sess_a/turns/nope/skill-draft").status_code == 404


def test_approval_never_replaces_an_existing_skill(client: TestClient, workspace: Path) -> None:
    built = client.post("/api/skills/build", json={"name": "weekly-report", "description": "Mine.", "body": "Keep."})
    assert built.status_code == 200, built.text
    draft = _draft(client, *_turn(workspace))
    clash = client.post(
        f"/api/skill-drafts/{draft['candidate_id']}/decision", json={"decision": "approved", "name": "weekly-report"}
    )
    assert clash.status_code == 409 and "skill_name_taken" in clash.text
