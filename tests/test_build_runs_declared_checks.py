"""RU-22 — once the model has finished, Build runs the declared checks itself.

In RU-J4 the model ran `python3 -m unittest test_pricing -v` where the project
declared `python3 -m unittest -q`, so the turn read *Not verified* although the
tests passed. The runtime now proposes each declared check that did not run
after the last change, exactly as written, through the same governed command
path as any call the model makes, and the model closes the turn after reading
the results.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from raiker.control.build_outcome import check_command, checks_due, classify_build_turn
from raiker.models.contracts import ModelResponse, ToolCallProposal
from raiker.storage.sqlite import SQLiteStore
from tests.test_bug_346_accepted_build_write import (
    BUILD_WRITE_GATES,
    RELAY,
    _turn_on,
    client,
    headers,
    workspace,
)
from tests.test_turn_resume_after_approval import ScriptedRouter, scripted_model

__all__ = ["client", "headers", "scripted_model", "workspace"]

_WRITE = {"tool_name": "write_file", "status": "success", "created_at": "2026-11-25T10:00:00Z",
          "completed_at": "2026-11-25T10:00:00Z", "arguments_json": '{"path": "pricing.py"}'}


def test_a_check_that_never_ran_is_due() -> None:
    assert checks_due(tool_actions=[_WRITE], command_runs=[], checks=["python3 -m unittest -q"]) == [
        "python3 -m unittest -q"
    ]


def test_a_check_run_in_another_form_is_still_due() -> None:
    other = {"safe_display": "python3 -m unittest test_pricing -v", "state": "succeeded", "exit_code": 0,
             "started_at": "2026-11-25T10:00:05Z", "cwd": "."}
    assert checks_due(tool_actions=[_WRITE], command_runs=[other], checks=["python3 -m unittest -q"]) == [
        "python3 -m unittest -q"
    ]


def test_nothing_is_due_without_a_change_or_without_checks() -> None:
    assert checks_due(tool_actions=[], command_runs=[], checks=["pytest -q"]) == []
    assert checks_due(tool_actions=[_WRITE], command_runs=[], checks=[]) == []


def test_a_check_already_put_to_the_owner_is_not_asked_again() -> None:
    """With Shell commands off an approval is recorded and nothing runs, so the
    check stayed due and the same question came back after every approval."""
    check = "python3 -m unittest -q"
    asked = {"tool_name": "shell", "status": "failed", "arguments_json": '{"command": "python3 -m unittest -q"}'}
    assert checks_due(tool_actions=[_WRITE, asked], command_runs=[], checks=[check]) == []
    # A change made after the question makes the check due once more.
    assert checks_due(tool_actions=[_WRITE, asked, _WRITE], command_runs=[], checks=[check]) == [check]
    assert checks_due(tool_actions=[_WRITE, asked], command_runs=[], checks=[check, "ruff check ."]) == ["ruff check ."]


def test_a_refused_grant_command_was_never_put_to_the_owner() -> None:
    refused = {"tool_name": "run_command", "status": "denied", "arguments_json": '{"command": "pytest -q"}'}
    assert checks_due(tool_actions=[_WRITE, refused], command_runs=[], checks=["pytest -q"]) == ["pytest -q"]


def test_a_check_is_due_in_the_selected_repository() -> None:
    """The runtime proposed the check at the workspace root, where a repository
    in a sub-folder has no tests, and the outcome then refused that run."""
    check = "python3 -m unittest -q"
    at_root = {"safe_display": check, "state": "failed", "exit_code": 5,
               "started_at": "2026-11-25T10:00:05Z", "cwd": "."}
    asked_at_root = {"tool_name": "shell", "status": "failed", "arguments_json": json.dumps({"command": check})}
    actions = [_WRITE, asked_at_root]
    assert checks_due(
        tool_actions=actions, command_runs=[at_root], checks=[check], expected_cwd="apps/stats") == [check]
    proposed = check_command(check, "apps/stats")
    assert proposed == f"cd apps/stats && {check}"
    assert check_command(check, ".") == check_command(check, None) == check
    asked = {"tool_name": "shell", "status": "failed", "arguments_json": json.dumps({"command": proposed})}
    assert checks_due(tool_actions=[*actions, asked], command_runs=[at_root], checks=[check],
                      expected_cwd="apps/stats") == []
    waiting = {**asked, "status": "approval_required"}
    outcome = classify_build_turn(tool_actions=[_WRITE, waiting], command_runs=[], checks=[check],
                                  expected_cwd="apps/stats")
    assert outcome["outcome"] == "blocked"


def _shell_rows(workspace: Path, session_id: str) -> list[dict[str, Any]]:
    with SQLiteStore(workspace).connect() as connection:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT tool_name, arguments_json, status FROM tool_actions "
                "WHERE session_id = ? AND tool_name = 'shell'",
                (session_id,),
            )
        ]


def test_build_proposes_the_declared_check_after_the_model_finishes(
    workspace: Path,
    client: TestClient,
    headers: dict[str, str],
    scripted_model: ScriptedRouter,
    offline_default_model: None,
) -> None:
    scripted_model.responses = [
        ModelResponse(
            text="Writing pricing.py.",
            tool_calls=[ToolCallProposal("call_w", "write_file", {"path": "pricing.py", "text": "RATE = 0.1\n"})],
        ),
        ModelResponse(text="Done."),
        ModelResponse(text="The declared check is waiting for you."),
    ]
    for capability in (*BUILD_WRITE_GATES, RELAY):
        _turn_on(client, headers, capability)
    project = client.post("/api/projects", json={"name": "Pricing"}, headers=headers).json()
    pid = project["project_id"]
    put = client.put(f"/api/projects/{pid}/context", json={"checks": ["python3 -m unittest -q"]}, headers=headers)
    assert put.status_code == 200, put.text
    # Build works in the selected project; new sessions are stamped with it.
    selected = client.put("/api/projects/selection", json={"project_id": pid}, headers=headers)
    assert selected.status_code == 200, selected.text

    resp = client.post(
        "/api/prompts",
        json={"text": "Create pricing.py.", "surface": "build", "project_id": pid,
              "capability_modes": {}, "approval_mode": "manual"},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    parked = resp.json()
    approval_id = str(parked["approval"]["approval_id"])
    session_id = str(parked["session_id"])
    client.post(f"/api/approvals/{approval_id}/resolve", json={"approve": True, "reason": "ok"}, headers=headers)
    resumed = client.post(f"/api/approvals/{approval_id}/resume", headers=headers)
    assert resumed.status_code == 200, resumed.text

    rows = _shell_rows(workspace, session_id)
    assert rows, "the runtime proposed no declared check"
    assert '"python3 -m unittest -q"' in rows[0]["arguments_json"]

    # Shell commands is off, so this approval is only recorded. The turn ends
    # there instead of asking the same question again.
    scripted_model.responses = [ModelResponse(text="The check did not run.") for _ in range(3)]
    check_approval = str(resumed.json()["approval"]["approval_id"])
    client.post(f"/api/approvals/{check_approval}/resolve", json={"approve": True, "reason": "ok"}, headers=headers)
    closed = client.post(f"/api/approvals/{check_approval}/resume", headers=headers)
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] != "needs_approval"
    assert len(_shell_rows(workspace, session_id)) == 1
