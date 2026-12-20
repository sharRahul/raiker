"""Edit first on a whole-file write: the owner's text replaces the proposal.

As in an editor's diff view, the owner adjusts the proposed content and then
approves their own version. The original is denied with the replacement named,
and the replacement goes through its own approval, so nothing runs that the
owner has not read.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from tests.test_bug_62_task_approval_executes import _pending, client, headers, workspace

__all__ = ["client", "headers", "workspace"]


def test_the_owner_text_replaces_a_write_and_runs_only_when_approved(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    _pending(workspace, tool_name="write_file", arguments={"path": "notes.txt", "text": "draft\n"})
    replaced = client.post(
        "/api/approvals/appr_1/replace",
        json={"text": "final\n", "reason": "edited first"},
        headers=headers,
    )
    assert replaced.status_code == 200, replaced.text
    body = replaced.json()
    assert body["status"] == "denied"
    new_id = body["replacement_approval_id"]
    assert not (workspace / "notes.txt").exists()

    detail = client.get(f"/api/approvals/{new_id}", headers=headers).json()
    assert detail["approval"]["status"] == "pending"


def test_an_empty_or_unchanged_text_is_refused(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    _pending(workspace, tool_name="write_file", arguments={"path": "notes.txt", "text": "draft\n"})
    empty = client.post("/api/approvals/appr_1/replace", json={"text": "  "}, headers=headers)
    assert empty.status_code == 400
    same = client.post("/api/approvals/appr_1/replace", json={"text": "draft\n"}, headers=headers)
    assert same.status_code == 409


def test_the_parked_turn_hears_that_the_owner_version_ran(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    """Live finding: after Apply my version the reply said the write was refused.

    The original's turn first hears "replaced"; once the replacement executes,
    it must hear that the owner's version ran, or the model reports a refusal.
    """
    import json

    from raiker.storage.sqlite import SQLiteStore

    _pending(workspace, tool_name="write_file", arguments={"path": "notes.txt", "text": "draft\n"})
    store = SQLiteStore(workspace)
    principal_id = "principal_owner"  # the fixture's signed-in owner
    store.insert_suspended_turn(
        {
            "approval_id": "appr_1",
            "session_id": "sess_chat",
            "turn_id": "turn_a",
            "request_id": "req_a",
            "principal_id": principal_id,
            "action_id": "act_1",
            "tool_name": "write_file",
            "call_id": "call_a",
            "prompt_text": "write the file",
            "messages_json": json.dumps([{"role": "user", "content": "write the file"}]),
            "options_json": "{}",
            "client_json": "{}",
        }
    )
    replaced = client.post(
        "/api/approvals/appr_1/replace", json={"text": "final\n"}, headers=headers
    ).json()
    new_id = replaced["replacement_approval_id"]
    before = json.loads(str(store.load_suspended_turn("appr_1")["outcome_json"]))  # type: ignore[index]
    assert before["status"] == "rejected"

    resolved = client.post(
        f"/api/approvals/{new_id}/resolve", json={"approve": True, "reason": "mine"}, headers=headers
    )
    assert resolved.status_code == 200, resolved.text
    assert (workspace / "notes.txt").read_text() == "final\n"
    after = json.loads(str(store.load_suspended_turn("appr_1")["outcome_json"]))  # type: ignore[index]
    assert after["status"] == "success"
    assert after["executed"] is True
    assert "edited version" in after["note"]
