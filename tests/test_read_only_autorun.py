"""Read-only shell commands run without asking; everything else still asks.

Claude Code runs `ls`, `cat`, `git status`, `git diff` and `grep` without a
prompt in its default mode. Raiker does the same for every part of a command,
while a Deny on shell execution still refuses them outright.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import new_id
from raiker.events.writer import EventLogWriter
from raiker.runtime.authority.models import Principal, PrincipalType, RiskLevelValue
from raiker.runtime.authority.router import GovernedAction, RuntimeAuthority
from raiker.runtime.executors import build_default_executor_registry
from raiker.storage.sqlite import SQLiteStore


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    (ws / "README.md").write_text("hello\n", encoding="utf-8")
    return ws


@pytest.fixture
def store(ws: Path) -> SQLiteStore:
    store = SQLiteStore(ws)
    store.upsert_capability_gate_state(
        {
            "capability": "shell_execution",
            "state": "enabled_runtime",
            "runtime_mode": "",
            "reason": "test",
            "requested_by": "principal_owner",
            "activated_by": "principal_owner",
            "requested_at": "2026-12-19T00:00:00Z",
            "activated_at": "2026-12-19T00:00:00Z",
            "created_at": "2026-12-19T00:00:00Z",
            "updated_at": "2026-12-19T00:00:00Z",
        }
    )
    return store


@pytest.fixture
def authority(ws: Path, store: SQLiteStore) -> RuntimeAuthority:
    return RuntimeAuthority(
        store, EventLogWriter(store), executor_registry=build_default_executor_registry(ws, store)
    )


def _ai() -> Principal:
    return Principal(
        principal_id="ai_worker",
        principal_type=PrincipalType.AI_AGENT,
        display_name="AI",
        role_ids=("rl_assistant",),
        is_active=True,
    )


def _human(store: SQLiteStore) -> Principal:
    raw = store.get_principal("principal_owner")
    assert raw is not None
    raw["principal_type"] = PrincipalType(raw["principal_type"])
    return Principal(**raw)


def _shell(command: str) -> GovernedAction:
    return GovernedAction(
        action_id=new_id("act_"),
        principal_id="ai_worker",
        action_type="shell_execution",
        tool_or_service_name="shell",
        arguments={"command": command},
        risk_level=RiskLevelValue.MEDIUM,
        session_id="sess_test",
        turn_id="turn_test",
    )


@pytest.mark.parametrize("command", ["cat README.md", "ls | head -n 1", "git status"])
def test_read_only_commands_do_not_ask(authority: RuntimeAuthority, command: str) -> None:
    result = authority.route_action(_shell(command), _ai())
    assert result.decision != "needs_approval", result


def test_a_command_that_may_write_still_asks(authority: RuntimeAuthority) -> None:
    result = authority.route_action(_shell("npm install"), _ai())
    assert result.decision == "needs_approval"


def test_deny_still_wins_over_read_only(authority: RuntimeAuthority, store: SQLiteStore) -> None:
    assert (
        authority.set_capability_decision_mode("shell_execution", "deny", _human(store), "test")
        is None
    )
    result = authority.route_action(_shell("ls"), _ai())
    assert result.decision == "deny"
