"""WorktreeCreate, WorktreeRemove, Elicitation and ElicitationResult reach hooks."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.hooks.contracts import DISPATCHED_HOOK_EVENTS, HOOK_EVENTS
from raiker.hooks.dispatcher import HookDispatcher
from raiker.hooks.observe import observe
from raiker.storage.sqlite import SQLiteStore

NEW = {"WorktreeCreate", "WorktreeRemove", "Elicitation", "ElicitationResult"}


@pytest.fixture()
def seen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    (tmp_path / "config").mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    rule = [
        {
            "matcher": "*",
            "handlers": [{"id": "w", "type": "builtin", "builtin": "block_destructive_shell"}],
        }
    ]
    (tmp_path / "config" / "hooks.json").write_text(
        json.dumps({"schema_version": "1.0", "hooks": {event: rule for event in NEW}}),
        encoding="utf-8",
    )
    calls: list[tuple[str, dict[str, Any]]] = []
    original = HookDispatcher.dispatch

    def spy(self: HookDispatcher, hook_input: Any, **kwargs: Any) -> Any:
        calls.append((hook_input.event_name, dict(hook_input.context)))
        return original(self, hook_input, **kwargs)

    monkeypatch.setattr(HookDispatcher, "dispatch", spy)
    monkeypatch.chdir(tmp_path)
    return calls


def test_the_new_events_are_accepted_and_dispatched() -> None:
    assert NEW <= HOOK_EVENTS
    assert NEW <= DISPATCHED_HOOK_EVENTS


def test_observe_reaches_a_configured_rule(
    seen: list[tuple[str, dict[str, Any]]], tmp_path: Path
) -> None:
    observe(SQLiteStore(tmp_path), "WorktreeCreate", {"branch": "raiker/x"})
    assert seen == [("WorktreeCreate", {"branch": "raiker/x"})]


def test_observe_never_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("no")

    monkeypatch.setattr("raiker.hooks.factory.dispatcher_for_workspace", boom)
    observe(SQLiteStore(tmp_path), "WorktreeRemove", {})


def test_worktree_create_and_remove_fire(
    seen: list[tuple[str, dict[str, Any]]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.control import build_worktrees
    from raiker.control.dashboard import DashboardService

    monkeypatch.setattr(
        build_worktrees,
        "create_worktree",
        lambda *_a: {
            "status": "success",
            "branch": "raiker/t",
            "local_subpath": "r.worktrees/t",
            "base": "main",
        },
    )
    monkeypatch.setattr(
        build_worktrees, "remove_worktree", lambda *_a: {"status": "success", "branch": "raiker/t"}
    )
    service = DashboardService(tmp_path)
    store = service.store
    assert store.insert_code_repo(
        repo_id="repo_main",
        owner_principal_id="principal_owner",
        kind="local",
        label="r",
        local_subpath="r",
        branch="main",
    )
    created = service.create_code_worktree("repo_main", "t", owner_principal_id="principal_owner")
    assert created.ok
    removed = service.remove_code_worktree(
        str(created.data["repo_id"]), owner_principal_id="principal_owner"
    )
    assert removed.ok
    names = [name for name, _ in seen]
    assert names == ["WorktreeCreate", "WorktreeRemove"]
    assert seen[1][1]["branch_kept"] == "raiker/t"


def test_an_mcp_question_fires_both_events_without_the_answers(
    seen: list[tuple[str, dict[str, Any]]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.runtime import mcp_elicitation

    monkeypatch.setattr(
        mcp_elicitation, "ask", lambda *_a, **_k: {"action": "accept", "content": {"pin": "1234"}}
    )
    result = mcp_elicitation.observed_ask(
        SQLiteStore(tmp_path), "sess_q", "srv", {"message": "PIN?"}
    )
    assert result["action"] == "accept"
    assert seen == [
        ("Elicitation", {"server": "srv", "mode": "form"}),
        ("ElicitationResult", {"server": "srv", "mode": "form", "action": "accept"}),
    ]
    assert "1234" not in json.dumps(seen)
