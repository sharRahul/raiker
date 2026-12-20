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
