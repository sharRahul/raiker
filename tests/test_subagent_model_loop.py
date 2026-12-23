"""A model-driven subagent: its own context, its own steps, the same governance."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from raiker.agents.model_loop import MEMORY_TOOL, ModelStepSource, memory_path, read_memory
from raiker.agents.orchestration import SubagentRunner, SubagentSpec
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.models.contracts import ModelMessage, ModelResponse, ToolCallProposal, ToolSpec
from raiker.models.tool_call_validation import tool_spec
from raiker.storage.sqlite import SQLiteStore
from tests.directory_links import link_directory


@pytest.fixture()
def ws(tmp_path: Path) -> Path:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    (tmp_path / "notes.txt").write_text("the answer is 42\n", encoding="utf-8")
    return tmp_path


def _scripted(*replies: ModelResponse) -> tuple[Any, list[list[ModelMessage]]]:
    seen: list[list[ModelMessage]] = []
    queue = list(replies)

    def call(messages: list[ModelMessage], _tools: list[ToolSpec]) -> ModelResponse:
        seen.append(list(messages))
        return queue.pop(0)

    return call, seen


def _reply(text: str = "", *calls: tuple[str, dict[str, Any]]) -> ModelResponse:
    proposals = [
        ToolCallProposal(call_id=f"c{i}", tool_name=name, arguments=args)
        for i, (name, args) in enumerate(calls)
    ]
    return ModelResponse(text=text, tool_calls=proposals)


def _run(ws: Path, source: ModelStepSource, allowed: set[str]) -> Any:
    spec = SubagentSpec(
        parent_task_id="turn_1",
        name="scout",
        objective="Find the answer",
        depth=1,
        max_depth=2,
        max_steps=10,
        max_runtime_seconds=60,
        allowed_tools=frozenset(allowed),
        steps=(),
        max_tool_calls=10,
        max_tokens=100_000,
    )
    return SubagentRunner(ws, SQLiteStore(ws)).run(
        spec, principal_id="principal_owner", step_source=source
    )


def test_the_model_reads_then_answers_from_what_it_read(ws: Path) -> None:
    call, seen = _scripted(_reply("", ("read_file", {"path": "notes.txt"})), _reply("It is 42."))
    source = ModelStepSource(
        call_model=call,
        objective="What is the answer?",
        instructions="Be brief.",
        tools=[tool_spec("read_file")],
    )
    outcome = _run(ws, source, {"read_file"})
    assert outcome.ok, outcome.reason_code
    assert source.final_text() == "It is 42."
    second = seen[1]
    assert second[0].role == "system" and "Be brief." in second[0].content
    assert second[-1].role == "tool" and "42" in second[-1].content


def test_a_tool_outside_its_list_is_refused_and_the_model_is_told(ws: Path) -> None:
    call, seen = _scripted(_reply("", ("git_log", {})), _reply("Could not."))
    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[tool_spec("read_file")]
    )
    outcome = _run(ws, source, {"read_file"})
    assert outcome.ok
    assert "tool_not_allowed_for_this_subagent" in seen[1][-1].content


def test_a_proposed_write_is_parked_not_applied(ws: Path) -> None:
    call, seen = _scripted(
        _reply("", ("write_file", {"path": "out.txt", "text": "x"})),
        _reply("Proposed the file."),
    )
    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[tool_spec("write_file")]
    )
    outcome = _run(ws, source, {"read_file", "write_file"})
    assert outcome.ok, outcome.reason_code
    assert not (ws / "out.txt").exists()
    assert "approval_required" in seen[1][-1].content
    assert "parked" in outcome.summary


def test_it_stops_at_its_turn_budget(ws: Path) -> None:
    call, _seen = _scripted(*[_reply("", ("read_file", {"path": "notes.txt"})) for _ in range(3)])
    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[tool_spec("read_file")], max_turns=2
    )
    outcome = _run(ws, source, {"read_file"})
    assert not outcome.ok
    assert outcome.reason_code == "subagent_turn_budget_exceeded"


def test_its_last_turn_answers_without_tools(ws: Path) -> None:
    tools_seen: list[int] = []
    replies = [_reply("", ("read_file", {"path": "notes.txt"})), _reply("Partial: 42, not checked further.")]

    def call(messages: list[ModelMessage], tools: list[ToolSpec]) -> ModelResponse:
        tools_seen.append(len(tools))
        return replies.pop(0)

    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[tool_spec("read_file")], max_turns=2
    )
    outcome = _run(ws, source, {"read_file"})
    assert outcome.ok
    assert tools_seen == [1, 0]
    assert source.final_text().startswith("Partial")


def test_memory_is_read_in_and_only_its_own_file_is_written(ws: Path) -> None:
    path = memory_path(ws, "project", "scout", "principal_owner")
    assert path is not None
    path.parent.mkdir(parents=True)
    path.write_text("Tests live in tests/.\n", encoding="utf-8")
    call, seen = _scripted(
        _reply("", (MEMORY_TOOL, {"text": "Tests live in tests/.\nAnswer is in notes.txt.\n"})),
        _reply("Saved."),
    )
    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[], memory=(path, ws)
    )
    outcome = _run(ws, source, {"read_file"})
    assert outcome.ok
    assert "Tests live in tests/." in seen[0][0].content
    assert source.memory_updated
    assert "notes.txt" in read_memory(path, ws)


def test_a_linked_memory_folder_is_never_written(
    ws: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    outside = tmp_path_factory.mktemp("outside")
    (ws / ".raiker" / "agent-memory").mkdir(parents=True)
    link_directory(ws / ".raiker" / "agent-memory" / "scout", outside)
    path = memory_path(ws, "project", "scout", "principal_owner")
    assert path is not None
    call, seen = _scripted(_reply("", (MEMORY_TOOL, {"text": "x"})), _reply("done"))
    source = ModelStepSource(
        call_model=call, objective="o", instructions="", tools=[], memory=(path, ws)
    )
    _run(ws, source, {"read_file"})
    assert "agent_memory_path_unsafe" in seen[1][-1].content
    assert list(outside.iterdir()) == []


def test_a_model_fault_fails_the_subagent_by_name(ws: Path) -> None:
    def broken(_m: list[ModelMessage], _t: list[ToolSpec]) -> ModelResponse:
        raise RuntimeError("down")

    source = ModelStepSource(call_model=broken, objective="o", instructions="", tools=[])
    outcome = _run(ws, source, {"read_file"})
    assert outcome.reason_code == "subagent_model_failed"


def test_spawn_without_steps_runs_the_model_on_the_turns_model(ws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from raiker.agents.turn_model import current_turn_model
    from raiker.runtime.identity.lifecycle import TurnMachineIdentityLifecycle
    from raiker.tools import subagent_tools

    folder = ws / ".raiker" / "agents"
    folder.mkdir(parents=True)
    (folder / "scout.md").write_text("---\nname: scout\ntools: read_file\nmemory: local\n---\nBe brief.\n", encoding="utf-8")
    call, seen = _scripted(_reply("", ("read_file", {"path": "notes.txt"})), _reply("42."))
    chosen: list[tuple[str, str]] = []

    def fake_call(_store: Any, _owner: str, provider: str, model: str, _s: str, _t: str) -> Any:
        chosen.append((provider, model))
        return call

    monkeypatch.setattr(subagent_tools, "_model_call", fake_call)
    monkeypatch.setattr(
        "raiker.runtime.authority.admission.capability_admission",
        lambda *_a, **_k: type("A", (), {"gate_enabled": True, "denied_by_mode": False})(),
    )
    store = SQLiteStore(ws)
    lifecycle = TurnMachineIdentityLifecycle(ws, store)
    parent = lifecycle.start(owner_principal_id="principal_owner", session_id="sess_m", turn_id="turn_m", role_ids=("assistant",))
    token = current_turn_model.set(("openai", "gpt-test"))
    try:
        result = subagent_tools.spawn_subagent(
            ws,
            {"objective": "What is the answer?", "agent": "scout"},
            store=store,
            principal_id="principal_owner",
            owner_principal_id="principal_owner",
            parent_identity=parent,
            session_id="sess_m",
            turn_id="turn_m",
        )
    finally:
        current_turn_model.reset(token)
    assert result["status"] == "success", result
    assert result["mode"] == "model"
    assert chosen == [("openai", "gpt-test")]
    assert result["content"].endswith("42.")
    assert "Be brief." in seen[0][0].content
