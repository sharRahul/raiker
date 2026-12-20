"""Accept edits: file changes in the workspace run without a prompt, as in Claude Code.

Everything else still asks, and the edit itself still crosses every check:
protected paths, the workspace boundary and the critical floor.
"""

from pathlib import Path
from typing import Any

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import new_id
from raiker.contracts.models import ToolAction
from raiker.policy.config import StaticPolicyConfig
from raiker.policy.engine import PolicyEngine
from raiker.storage.sqlite import SQLiteStore
from tests.machine_identity_helpers import IdentityBoundTestBroker


@pytest.fixture
def broker(tmp_path: Path) -> tuple[IdentityBoundTestBroker, Path]:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("original", encoding="utf-8")
    bootstrap_owner("owner", "Owner", workspace_root=workspace)
    store = SQLiteStore(workspace)
    store.upsert_capability_gate_state(
        {
            "capability": "file_write_execution",
            "state": "enabled_runtime",
            "reason": "Owner enabled files",
            "created_at": "2026-12-20T00:00:00Z",
            "updated_at": "2026-12-20T00:00:00Z",
        }
    )
    return IdentityBoundTestBroker(
        workspace_root=workspace,
        policy_engine=PolicyEngine(StaticPolicyConfig(workspace)),
        store=store,
        principal_id="principal_owner",
    ), workspace


def _run(
    broker: IdentityBoundTestBroker,
    tool: str,
    arguments: dict[str, Any],
    mode: str,
    risk: str = "medium",
) -> Any:
    result, _ = broker.execute(
        ToolAction(new_id("act_"), tool, arguments, risk, True),
        session_id="session",
        turn_id=new_id("turn_"),
        approval_mode=mode,
    )
    return result


def test_a_workspace_edit_runs_without_asking(broker: tuple[IdentityBoundTestBroker, Path]) -> None:
    b, workspace = broker
    result = _run(b, "write_file", {"path": "notes.txt", "text": "changed"}, "accept_edits")
    assert result.status == "success"
    assert (workspace / "notes.txt").read_text(encoding="utf-8") == "changed"


def test_manual_still_asks_for_the_same_edit(broker: tuple[IdentityBoundTestBroker, Path]) -> None:
    b, workspace = broker
    result = _run(b, "write_file", {"path": "notes.txt", "text": "changed"}, "manual")
    assert result.status == "approval_required"
    assert (workspace / "notes.txt").read_text(encoding="utf-8") == "original"


def test_a_command_still_asks(broker: tuple[IdentityBoundTestBroker, Path]) -> None:
    b, _ = broker
    result = _run(b, "shell", {"command": "touch made.txt"}, "accept_edits")
    assert result.status == "approval_required"


@pytest.mark.parametrize("path", [".git/config", ".raiker/x.txt", "../outside.txt"])
def test_protected_and_outside_paths_are_never_written(
    broker: tuple[IdentityBoundTestBroker, Path], path: str
) -> None:
    b, workspace = broker
    result = _run(b, "write_file", {"path": path, "text": "nope"}, "accept_edits")
    assert result.status != "success"
    assert not (workspace / path).exists() or path.startswith(".raiker")
    if path.startswith(".raiker"):
        assert not (workspace / ".raiker" / "x.txt").exists()


def test_a_critical_edit_still_asks(broker: tuple[IdentityBoundTestBroker, Path]) -> None:
    b, workspace = broker
    result = _run(
        b, "write_file", {"path": "notes.txt", "text": "changed"}, "accept_edits", risk="critical"
    )
    assert result.status != "success"
    assert (workspace / "notes.txt").read_text(encoding="utf-8") == "original"
