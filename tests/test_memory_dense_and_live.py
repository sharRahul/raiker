"""Memory that stays dense (Hermes) and live within a conversation (Claude).

* A save that repeats a remembered fact is not stored twice.
* ``replaces`` patches a fact: the old record is superseded, not piled on.
* A memory kept mid-conversation reaches the rest of that conversation, in the
  per-turn tail, while the frozen brief (the cached prefix) stays as it was.
* Every few user turns the model is asked to review the conversation for
  memories it missed.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.models import PolicyDecision, ToolAction
from raiker.memory.governance import GovernedMemoryService
from raiker.models.contracts import ModelMessage
from raiker.runtime import orchestrator as orch
from raiker.storage.sqlite import SQLiteStore

OWNER = "principal_owner"


@pytest.fixture
def ws(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    root.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=root)
    return root


@pytest.fixture
def store(ws: Path) -> SQLiteStore:
    return SQLiteStore(ws)


def _save(service: GovernedMemoryService, text: str, **extra: Any) -> dict[str, Any]:
    action = ToolAction(
        action_id=f"act_{abs(hash((text, tuple(extra.items()))))}",
        tool_name="memory_write",
        arguments={"text": text, "scope": "user", **extra},
        risk_level="medium",
        requires_approval=True,
    )
    decision = PolicyDecision(
        decision_id="pol_1",
        action_id=action.action_id,
        decision="allow",
        reasons=["test"],
        requires_user_approval=False,
    )
    return service.write_from_action(
        action, decision, session_id="sess_1", turn_id=None, client=None, owner_principal_id=OWNER
    )


def test_a_repeated_fact_is_not_stored_twice(store: SQLiteStore, ws: Path) -> None:
    service = GovernedMemoryService(ws, store=store)
    first = _save(service, "The owner prefers tabs over spaces in Python files.")
    again = _save(service, "The owner prefers tabs over spaces in Python files")
    assert again["already_remembered"] is True
    assert again["memory_id"] == first["memory_id"]
    assert len(store.list_approved_memory(owner_principal_id=OWNER)) == 1


def test_replaces_patches_the_fact_instead_of_adding_a_copy(store: SQLiteStore, ws: Path) -> None:
    service = GovernedMemoryService(ws, store=store)
    old = _save(service, "The deploy target is staging-east.")
    new = _save(service, "The deploy target is staging-west.", replaces=old["memory_id"])
    assert new["replaced_memory_id"] == old["memory_id"]
    live = store.list_approved_memory(owner_principal_id=OWNER)
    assert [row["memory_id"] for row in live] == [new["memory_id"]]


def test_replaces_must_name_one_of_the_owners_memories(store: SQLiteStore, ws: Path) -> None:
    service = GovernedMemoryService(ws, store=store)
    result = _save(service, "Something new.", replaces="mem_not_there")
    assert result["error"]["type"] == "memory_to_replace_not_found"
    assert store.list_approved_memory(owner_principal_id=OWNER) == []


def _tail(store: SQLiteStore, session: str = "sess_1") -> list[ModelMessage]:
    events: list[str] = []
    fake = SimpleNamespace(
        tool_broker=SimpleNamespace(store=store),
        _source_owner=lambda _e: OWNER,
        _event=lambda _env, name, _payload: events.append(name),
    )
    tail: list[ModelMessage] = []
    orch.RuntimeOrchestrator._append_memory_tail(fake, SimpleNamespace(session_id=session), tail)  # type: ignore[arg-type]
    return tail


def test_a_memory_kept_mid_conversation_reaches_the_same_conversation(
    store: SQLiteStore, ws: Path
) -> None:
    orch._BRIEF_SNAPSHOTS.clear()
    saved = _save(GovernedMemoryService(ws, store=store), "The owner's team ships on Thursdays.")
    tail = _tail(store)
    assert len(tail) == 1 and tail[0].turn_context
    assert saved["memory_id"] in tail[0].content and "Thursdays" in tail[0].content
    # Another conversation hears of it from its brief, not from this tail.
    assert _tail(store, session="sess_other") == []


def test_a_memory_already_in_the_frozen_brief_is_not_repeated(store: SQLiteStore, ws: Path) -> None:
    saved = _save(GovernedMemoryService(ws, store=store), "The owner's team ships on Thursdays.")
    orch._BRIEF_SNAPSHOTS[(OWNER, "sess_1")] = ("brief", {saved["memory_id"]: "digest"})
    try:
        assert _tail(store) == []
    finally:
        orch._BRIEF_SNAPSHOTS.clear()


def test_the_model_is_asked_to_review_for_memories_every_few_turns(store: SQLiteStore) -> None:
    calls: list[int] = []

    class Counting:
        def list_approved_memory(self, **_kw: Any) -> list[dict[str, Any]]:
            return []

        def list_turns(self, _session: str, limit: int = 50) -> list[int]:
            assert limit == -1
            return list(range(calls[-1]))

    for count in (9, 10, 11, 20):
        calls.append(count)
        tail = _tail(Counting())  # type: ignore[arg-type]
        assert (orch.MEMORY_REVIEW_PROMPT in [m.content for m in tail]) is (
            count % orch.MEMORY_REVIEW_INTERVAL == 0
        )
