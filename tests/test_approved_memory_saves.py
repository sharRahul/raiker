"""Approving a held memory save stores it, even with the approval relay off.

A sensitive fact (a phone number) is held for the owner. On an account, the
relay that carries an approval into an effect is off by default, so before this
fix **Approve** recorded the decision and stored nothing. Saving a memory the
owner has just read and approved is the owner's own choice, so it is carried
out; every other tool keeps the relay rule.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from raiker.approvals.execution import ApprovalExecutionBridge
from raiker.storage.sqlite import SQLiteStore
from tests.factories import tool_action
from tests.test_bug_346_accepted_build_write import client, headers, workspace

__all__ = ["client", "headers", "workspace"]

PHONE = "The owner's phone number is +1 415 555 0134."


def _first(workspace: Path, sql: str) -> str:
    with SQLiteStore(workspace).connect() as connection:
        return str(connection.execute(sql).fetchone()[0])


def _owner(workspace: Path) -> str:
    return _first(workspace, "SELECT user_id FROM users LIMIT 1")


def _hold(workspace: Path, tool_name: str, arguments: dict[str, object]) -> str:
    store = SQLiteStore(workspace)
    store.create_session("sess_chat", str(workspace), user_id=_owner(workspace))
    action = tool_action(
        tool_name, arguments, action_id="act_1", risk_level="high", requires_approval=True
    )
    store.insert_tool_action(
        action, session_id="sess_chat", turn_id="turn_a", status="approval_required"
    )
    store.insert_approval("appr_1", action)
    return "appr_1"


def _memories(workspace: Path) -> list[str]:
    with SQLiteStore(workspace).connect() as connection:
        return [str(r[0]) for r in connection.execute("SELECT text FROM approved_memory")]


def test_approving_a_held_memory_stores_it_on_an_account(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    approval_id = _hold(workspace, "memory_write", {"text": PHONE, "memory_type": "fact"})
    resp = client.post(
        f"/api/approvals/{approval_id}/resolve",
        json={"approve": True, "reason": "yes"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["executes_action"] is True, body
    assert body["status"] == "executed", body
    assert any("555 0134" in text for text in _memories(workspace)), body


def test_the_card_is_not_record_only_for_memory(workspace: Path, headers: dict[str, str]) -> None:
    owner = _first(
        workspace, "SELECT principal_id FROM principals WHERE principal_type = 'human' LIMIT 1"
    )
    bridge = ApprovalExecutionBridge(SQLiteStore(workspace))
    assert bridge.metadata_only_gate("memory_write", owner) is None
    # Every other relayable tool still says record only while the relay is off.
    assert bridge.metadata_only_gate("write_file", owner) is not None


def test_the_approval_answer_names_the_saved_memory(
    workspace: Path, client: TestClient, headers: dict[str, str]
) -> None:
    approval_id = _hold(workspace, "memory_write", {"text": PHONE, "memory_type": "fact"})
    body = client.post(
        f"/api/approvals/{approval_id}/resolve",
        json={"approve": True, "reason": "yes"},
        headers=headers,
    ).json()
    memory_id = body["execution"]["memory_id"]
    edited = client.put(
        f"/api/memory/{memory_id}",
        json={"text": "My phone number is +1 415 555 0199."},
        headers=headers,
    )
    assert edited.status_code == 200, edited.text
    assert any("0199" in text for text in _memories(workspace))


def test_a_held_memory_names_why_it_waits(tmp_path: Path) -> None:
    from raiker.memory.auto_keep import memory_hold_reason

    assert memory_hold_reason(None, None, {"text": PHONE}) == "memory_held_personal"
    assert memory_hold_reason(None, None, {"text": "I prefer short answers."}) is None
    assert (
        memory_hold_reason(
            None, None, {"text": "I prefer short answers."}, read_outside_material=True
        )
        == "memory_held_outside_material"
    )
