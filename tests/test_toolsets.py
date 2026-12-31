"""Named toolsets only ever narrow a turn, and hold where a tool would run."""

from __future__ import annotations

import asyncio
import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker import personas, toolsets
from raiker.api.app import create_app
from raiker.contracts.models import AgentResponse
from raiker.control.turn_receipt import build_turn_receipt
from raiker.gateway.agent_gateway import AgentGateway
from raiker.models.contracts import ModelResponse, ToolCallProposal, ToolSpec
from raiker.models.tool_call_validation import validate_tool_call
from raiker.models.tool_projection import project_specs, search_tools
from raiker.models.tool_registry import MODEL_EXPOSED_TOOLS
from raiker.storage.migrations import TOOLSETS_MIGRATION_ID, TOOLSETS_SQL
from raiker.storage.sqlite import SQLiteStore
from tests import test_turn_resume_after_approval as resume
from tests.test_channel_sender_routes import HEADERS, TELEGRAM, _update
from tests.test_channel_sender_routes import setup as channel_setup  # noqa: F401
from tests.test_turn_resume_after_approval import headers, scripted_model, workspace  # noqa: F401

READ_ONLY = {"name": "Read only", "description": "Looks, never touches.", "tools": ["read_file", "web_search"]}


@pytest.fixture()
def client(tmp_path: Path) -> TestClient:
    made = TestClient(create_app(tmp_path))
    response = made.post("/api/auth/register", json={"username": "owner", "password": "a-long-password-1"})
    assert response.status_code == 200, response.text
    made.headers.update({"Authorization": f"Bearer {response.json()['token']}"})
    return made


def _store(client: TestClient) -> SQLiteStore:
    return SQLiteStore(Path(client.app.state.workspace_root))  # type: ignore[attr-defined]


def _user(client: TestClient) -> str:
    principal = client.get("/api/auth/whoami").json()["principal_id"]
    return str(_store(client).principal_user_id(principal))


def _record(*tools: str) -> dict[str, Any]:
    return {"toolset_id": "t", "name": "Mine", "tools": list(tools), "problem": None}


# ── The reviewed sets ────────────────────────────────────────────────────────


def test_every_built_in_tool_name_exists() -> None:
    assert set(toolsets.BUILT_IN) == {"research", "coding", "messaging"}
    assert toolsets.ALWAYS_KEPT <= MODEL_EXPOSED_TOOLS
    for entry in toolsets.BUILT_IN.values():
        assert len(set(entry["tools"])) == len(entry["tools"])
        assert set(entry["tools"]) <= MODEL_EXPOSED_TOOLS


def test_a_built_in_set_leaves_out_what_would_reach_past_it() -> None:
    for entry in toolsets.BUILT_IN.values():
        assert not {"create_task", "cloud_execute", "remote_execute", "browser_act"} & set(entry["tools"])
    research = set(toolsets.BUILT_IN["research"]["tools"])
    assert not research & {"shell", "write_file", "edit_file", "git_push", "connector_write", "outlook_write"}


# ── Narrowing ────────────────────────────────────────────────────────────────


def _offered(tmp_path: Path, metadata: dict[str, Any]) -> set[str]:
    orchestrator = resume._orchestrator(tmp_path, resume.ScriptedRouter([]))
    envelope = resume._envelope("hello")
    envelope.prompt.metadata.update(metadata)
    orchestrator._preselect_turn_tools(envelope)
    # Everything a search could reveal counts as offered.
    orchestrator._revealed_tools.update(dict.fromkeys(MODEL_EXPOSED_TOOLS))
    return {spec.name for spec in orchestrator._turn_tool_specs()}


def test_a_toolset_is_always_a_subset_of_what_the_turn_had(tmp_path: Path) -> None:
    ceilings: list[list[str] | None] = [None, [], ["files"], ["web", "memory"], list(personas.FAMILIES)]
    records = [
        _record(), _record("read_file"), _record(*MODEL_EXPOSED_TOOLS),
        *(_record(*entry["tools"]) for entry in toolsets.BUILT_IN.values()),
    ]
    for ceiling, record in itertools.product(ceilings, records):
        persona = {"persona": {"persona_id": "p", "tool_ceiling": ceiling}}
        before = _offered(tmp_path, {**persona, "toolset": None})
        after = _offered(tmp_path, {**persona, "toolset": record})
        assert after == {name for name in before if toolsets.permits(record["tools"], name)}
        assert after <= before


def test_choosing_a_toolset_changes_no_permission_mode_or_incognito_state(client: TestClient) -> None:
    from raiker.api.routes_prompts import _build_envelope
    from raiker.api.schemas import PromptRequest

    store, principal = _store(client), client.get("/api/auth/whoami").json()["principal_id"]
    body = PromptRequest(text="hi", capability_modes={"web_fetch": "deny"}, approval_mode="manual")
    plain = _build_envelope(body, principal, store.paths.workspace_root)
    narrowed = _build_envelope(body, principal, store.paths.workspace_root, None, _record("web_fetch"))
    assert narrowed.options == plain.options
    store.create_session("sess_i", str(store.paths.workspace_root), user_id=_user(client))
    store.set_session_incognito("sess_i", True, _user(client))
    store.set_session_toolset("sess_i", "research", _user(client))
    session = store.load_session("sess_i") or {}
    assert session["incognito"] == 1 and session["toolset_id"] == "research"


def test_mcp_tools_need_their_own_entry() -> None:
    assert toolsets.permits(None, "mcp__files__read")
    assert not toolsets.permits({"read_file"}, "mcp__files__read")
    assert toolsets.permits({toolsets.CONNECTED_SERVERS}, "mcp__files__read")
    assert not toolsets.permits({toolsets.CONNECTED_SERVERS}, "shell")


def test_a_search_and_its_index_never_name_a_tool_outside_the_set() -> None:
    kept = frozenset({"read_file"})
    found = search_tools("commit my work", withheld=toolsets.withheld_tools(kept))
    assert found["matched"] == 0
    specs = [ToolSpec(name=name, description=name, parameters={}) for name in sorted(MODEL_EXPOSED_TOOLS)]
    for compact in (False, True):
        carried = project_specs(
            specs, compact=compact, permitted=lambda name: toolsets.permits(kept, name),
            mcp_specs=[ToolSpec(name="mcp__a__b", description="x", parameters={})],
        )
        assert {spec.name for spec in carried} <= kept | toolsets.ALWAYS_KEPT
        index = next(spec.description for spec in carried if spec.name == "tool_search")
        assert "git_commit" not in index and "mcp__a__b" not in index


# ── Refusal where a tool runs ────────────────────────────────────────────────


def _broker_call(tmp_path: Path, allowed: frozenset[str] | None, tool: str, arguments: dict[str, Any]) -> Any:
    orchestrator = resume._orchestrator(tmp_path, resume.ScriptedRouter([]))
    envelope = resume._envelope("go")
    store = orchestrator.tool_broker.store
    assert store is not None
    store.create_session(envelope.session_id, str(tmp_path))
    store.insert_turn(envelope.session_id, envelope.turn_id, "go")
    orchestrator.tool_broker.turn_toolset = allowed
    return orchestrator.tool_broker.execute(
        validate_tool_call(ToolCallProposal("c1", tool, arguments)), session_id=envelope.session_id, turn_id=envelope.turn_id,
        machine_identity=resume._identity_for(tmp_path, orchestrator, envelope),
    )


def test_a_direct_call_outside_the_set_is_refused_at_execution(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    result, decision = _broker_call(tmp_path, frozenset({"web_search"}), "read_file", {"path": "a.txt"})
    assert (result.status, decision.decision) == ("denied", "deny")
    assert decision.reasons[0] == "tool_not_in_toolset"
    result, decision = _broker_call(tmp_path, frozenset({"read_file"}), "read_file", {"path": "a.txt"})
    assert result.status == "success"


def test_being_in_a_set_never_answers_an_approval(tmp_path: Path) -> None:
    _result, without = _broker_call(tmp_path, None, "write_file", {"path": "b.txt", "text": "x"})
    _result, within = _broker_call(tmp_path, frozenset({"write_file"}), "write_file", {"path": "b.txt", "text": "x"})
    assert without.decision == within.decision == "needs_approval"
    assert not (tmp_path / "b.txt").exists()


def test_a_subagent_does_not_get_a_tool_its_turn_lacks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[frozenset[str]] = []

    def spawn(*_args: Any, withheld: frozenset[str], **_kwargs: Any) -> dict[str, Any]:
        seen.append(withheld)
        return {"status": "success"}

    monkeypatch.setattr("raiker.tools.subagent_tools.spawn_subagent", spawn)
    _broker_call(
        tmp_path, frozenset({"spawn_subagent", "glob"}), "spawn_subagent",
        {"objective": "look", "steps": [{"tool_name": "read_file", "arguments": {"path": "a"}}]},
    )
    assert seen and "read_file" in seen[0] and "glob" not in seen[0]


def test_the_model_is_told_and_the_turn_goes_on(tmp_path: Path) -> None:
    router = resume.ScriptedRouter([
        ModelResponse(text="", tool_calls=[ToolCallProposal("c1", "read_file", {"path": "a.txt"})]),
        ModelResponse(text="I could not open files with this toolset."),
    ])
    orchestrator = resume._orchestrator(tmp_path, router)
    envelope = resume._envelope("read a.txt")
    envelope.prompt.metadata["toolset"] = _record("web_search")
    store = orchestrator.tool_broker.store
    assert store is not None
    store.create_session(envelope.session_id, str(tmp_path))
    store.insert_turn(envelope.session_id, envelope.turn_id, "read a.txt")
    response = asyncio.run(
        orchestrator.ahandle(envelope, identity=resume._identity_for(tmp_path, orchestrator, envelope))
    )
    assert response.status == "completed"
    assert "'Mine' toolset" in " ".join(m.content for m in router.seen_messages[0] if m.role == "system")
    told = next(m.content for m in router.seen_messages[1] if m.role == "tool")
    assert "tool_not_in_toolset" in told and "outside the toolset" in told


# ── Failing closed ───────────────────────────────────────────────────────────


@pytest.mark.parametrize("record", [{}, "research", {"tools": "all"}, {"tools": [1]}, ["read_file"], {"tools": None}])
def test_a_damaged_record_keeps_only_the_harmless_tools(tmp_path: Path, record: object) -> None:
    assert toolsets.allowed_by(record) == frozenset()
    assert _offered(tmp_path, {"toolset": record}) <= toolsets.ALWAYS_KEPT


def test_an_unknown_set_offers_no_optional_tools_and_says_so(client: TestClient) -> None:
    store, user = _store(client), _user(client)
    record = toolsets.turn_record(store, user, "toolset_never_issued")
    assert record is not None and record["problem"] == "missing" and record["tools"] == []
    assert "could not be read" in toolsets.system_message(record)
    made = client.post("/api/toolsets", json=READ_ONLY).json()["toolset_id"]
    for damage in ("{", '"all"', '{"tools": []}', "[1]"):
        with store.connect() as connection:
            connection.execute("UPDATE toolsets SET tools_json = ?", (damage,))
        record = toolsets.turn_record(store, user, made)
        assert record is not None and record["problem"] == "damaged" and record["tools"] == []
    # Another account's set is no set of this owner's, and still not all tools.
    other = toolsets.turn_record(store, "user_someone_else", made)
    assert other is not None and other["problem"] == "missing"


def test_a_turn_that_names_no_set_has_its_conversations(tmp_path: Path) -> None:
    orchestrator = resume._orchestrator(tmp_path, resume.ScriptedRouter([]))
    envelope = resume._envelope("hello")
    store = orchestrator.tool_broker.store
    assert store is not None
    store.create_session(envelope.session_id, str(tmp_path))
    store.set_session_toolset(envelope.session_id, "messaging", None)
    orchestrator._preselect_turn_tools(envelope)
    assert orchestrator._turn_toolset == frozenset(toolsets.BUILT_IN["messaging"]["tools"])


def test_two_choices_are_intersected(client: TestClient) -> None:
    record = toolsets.turn_record(_store(client), _user(client), "research", "messaging")
    assert record is not None and record["name"] == "Research and Messaging"
    assert set(record["tools"]) == (
        set(toolsets.BUILT_IN["research"]["tools"]) & set(toolsets.BUILT_IN["messaging"]["tools"])
    )
    assert toolsets.turn_record(_store(client), _user(client), None, "all", "") is None


# ── Turns ────────────────────────────────────────────────────────────────────


@pytest.fixture()
def sent(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    seen: list[Any] = []

    async def answer(self: AgentGateway, envelope: Any, *args: Any, **kwargs: Any) -> AgentResponse:
        seen.append(envelope)
        return AgentResponse(
            request_id=envelope.request_id, session_id=envelope.session_id, turn_id=envelope.turn_id,
            status="completed", message="Done.",
        )

    async def ready(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(AgentGateway, "submit_prompt_async", answer)
    monkeypatch.setattr("raiker.api.routes_prompts._require_model_ready", ready)
    return seen


def test_a_chosen_set_stays_the_conversations_until_all_tools_is_chosen(client: TestClient, sent: list[Any]) -> None:
    first = client.post("/api/prompts", json={"text": "hi", "toolset_id": "research"})
    assert first.status_code == 200, first.text
    session_id = sent[0].session_id
    assert sent[0].prompt.metadata["toolset"]["name"] == "Research"
    assert client.get("/api/toolsets", params={"session_id": session_id}).json()["selected_id"] == "research"
    client.post("/api/prompts", json={"text": "again", "session_id": session_id})
    assert sent[1].prompt.metadata["toolset"]["name"] == "Research"
    client.post("/api/prompts", json={"text": "wide", "session_id": session_id, "toolset_id": "all"})
    assert "toolset" not in sent[2].prompt.metadata
    assert client.get("/api/toolsets", params={"session_id": session_id}).json()["selected_id"] is None


def test_a_channels_turns_use_its_set_and_the_conversations(
    channel_setup: tuple[Path, TestClient, str, str], sent: list[Any]  # noqa: F811
) -> None:
    ws, api, pairing_id, _project = channel_setup
    path = f"/api/channels/pairings/{pairing_id}/toolset"
    assert api.put(path, json={"toolset_id": "toolset_none"}).json().get("ok") is not True
    saved = api.put(path, json={"toolset_id": "messaging"})
    assert saved.status_code == 200, saved.text
    stale = api.put(path, json={"toolset_id": None, "expected_revision": "old"})
    assert stale.status_code == 409 or stale.json().get("reason_code") == "channel_conflict"
    assert api.post(TELEGRAM, headers=HEADERS, json=_update(1)).json()["routed"] is True
    record = sent[0].prompt.metadata["toolset"]
    assert record["name"] == "Messaging" and "shell" not in record["tools"]
    with SQLiteStore(ws).connect() as connection:
        connection.execute("UPDATE channel_pairings SET toolset_id = 'toolset_gone'")
    api.post(TELEGRAM, headers=HEADERS, json=_update(2))
    assert sent[1].prompt.metadata["toolset"]["tools"] == []


def test_a_resumed_turn_keeps_the_set_it_started_with(
    workspace: Path, headers: dict[str, str], scripted_model: Any, monkeypatch: pytest.MonkeyPatch,  # noqa: F811
) -> None:
    (workspace / "a.txt").write_text("hello", encoding="utf-8")
    plain = resume._envelope

    def with_set(prompt: str) -> Any:
        envelope = plain(prompt)
        envelope.prompt.metadata["toolset"] = _record("write_file")
        return envelope

    monkeypatch.setattr(resume, "_envelope", with_set)
    scripted_model.responses = [
        ModelResponse(text="Writing.", tool_calls=[resume._write_call()]),
        ModelResponse(text="", tool_calls=[ToolCallProposal("c2", "read_file", {"path": "a.txt"})]),
        ModelResponse(text="Done."),
    ]
    approval_id, _envelope = resume._park_turn(workspace, scripted_model)
    api = TestClient(create_app(workspace))
    api.post(f"/api/approvals/{approval_id}/resolve", json={"approve": True, "reason": "ok"}, headers=headers)
    resumed = api.post(f"/api/approvals/{approval_id}/resume", headers=headers)
    assert resumed.status_code == 200, resumed.text
    outcome = json.loads([m for m in scripted_model.seen_messages[-1] if m.role == "tool"][-1].content)
    assert outcome["executed"] is False and "tool_not_in_toolset" in outcome["reasons"]


def test_a_branch_keeps_its_sources_set(tmp_path: Path) -> None:
    from raiker.checkpoints.service import CheckpointService

    store = SQLiteStore(tmp_path)
    store.bootstrap()
    store.create_session("sess_a", str(tmp_path))
    store.set_session_toolset("sess_a", "research", None)
    service = CheckpointService(store)
    service.get_checkpoint = lambda _id: {"created_at": "2026-01-01T00:00:00Z"}  # type: ignore[method-assign, assignment, return-value]
    service._fork_seed = lambda _c: {  # type: ignore[method-assign, assignment]
        "source_session_id": "sess_a", "summary": "s", "runtime_state": {}, "memory_candidates": [],
    }
    made = service.execute_fork("cp")
    assert (store.load_session(str(made["session_id"])) or {})["toolset_id"] == "research"


def test_the_receipt_names_the_set() -> None:
    event = {"event_type": "toolset_applied", "payload": {"name": "Research", "problem": None}}
    assert build_turn_receipt("t", [event], local_providers=frozenset())["toolset"] == {
        "name": "Research", "problem": None,
    }
    assert build_turn_receipt("t", [], local_providers=frozenset())["toolset"] is None


# ── The owner's own sets ─────────────────────────────────────────────────────


def test_the_owner_adds_renames_and_removes_a_set(client: TestClient) -> None:
    made = client.post("/api/toolsets", json=READ_ONLY)
    assert made.status_code == 201, made.text
    toolset_id = made.json()["toolset_id"]
    renamed = client.put(f"/api/toolsets/{toolset_id}", json={**READ_ONLY, "name": "Looking"})
    assert renamed.json()["name"] == "Looking"
    names = [row["name"] for row in client.get("/api/toolsets").json()["toolsets"]]
    assert names == ["Research", "Coding", "Messaging", "Looking"]
    assert client.delete(f"/api/toolsets/{toolset_id}").json() == {
        "ok": True, "toolset_id": toolset_id, "conversations": 0,
    }
    assert client.delete(f"/api/toolsets/{toolset_id}").status_code == 404


@pytest.mark.parametrize(
    ("change", "status", "code"),
    [
        ({"name": " "}, 422, "toolset_name_required"),
        ({"name": "x" * 41}, 422, "toolset_name_too_long"),
        ({"name": "research"}, 409, "toolset_name_taken"),
        ({"name": "All Tools"}, 409, "toolset_name_taken"),
        ({"tools": ["root_shell"]}, 422, "unknown_tool:root_shell"),
        ({"tools": ["ask_owner_question"]}, 422, "toolset_tools_required"),
    ],
)
def test_a_set_that_cannot_be_saved_says_why(client: TestClient, change: dict[str, Any], status: int, code: str) -> None:
    refused = client.post("/api/toolsets", json={**READ_ONLY, **change})
    assert (refused.status_code, refused.json()["detail"]["reason_code"]) == (status, code)


def test_a_built_in_set_is_not_changed_or_removed(client: TestClient) -> None:
    assert client.put("/api/toolsets/coding", json=READ_ONLY).status_code == 409
    assert client.delete("/api/toolsets/coding").status_code == 409


def test_a_set_a_channel_uses_stays_and_a_conversations_does_not_widen(client: TestClient) -> None:
    store, user = _store(client), _user(client)
    toolset_id = client.post("/api/toolsets", json=READ_ONLY).json()["toolset_id"]
    store.create_session("sess_c", str(store.paths.workspace_root), user_id=user)
    store.set_session_toolset("sess_c", toolset_id, user)
    pairing = client.post(
        "/api/channels/pairings", json={"connector_id": "channel.webhooks", "display_name": "Door", "senders": ["a"]}
    )
    assert pairing.status_code in (200, 201), pairing.text
    pairing_id = pairing.json()["pairing_id"]
    assert store.set_channel_toolset(pairing_id, toolset_id)
    listed = next(row for row in client.get("/api/toolsets").json()["toolsets"] if row["toolset_id"] == toolset_id)
    assert listed["used_by_channels"] == ["Door"] and listed["used_by_conversations"] == 1
    refused = client.delete(f"/api/toolsets/{toolset_id}")
    assert (refused.status_code, refused.json()["detail"]["reason_code"]) == (409, "toolset_in_use")
    store.set_channel_toolset(pairing_id, None)
    assert client.delete(f"/api/toolsets/{toolset_id}").json()["conversations"] == 1
    record = toolsets.session_record(store, "sess_c")
    assert record is not None and record["problem"] == "missing" and record["tools"] == []


def test_the_migration_adds_to_an_existing_database(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.bootstrap()
    store.create_session("sess_old", str(tmp_path), title="Kept")
    with store.connect() as connection:
        connection.execute("DROP TABLE toolsets")
        connection.execute("ALTER TABLE sessions DROP COLUMN toolset_id")
        connection.execute("ALTER TABLE channel_pairings DROP COLUMN toolset_id")
        connection.execute("DELETE FROM migrations WHERE migration_id = ?", (TOOLSETS_MIGRATION_ID,))
    assert "DROP" not in TOOLSETS_SQL and "DELETE" not in TOOLSETS_SQL
    SQLiteStore(tmp_path).bootstrap()
    session = SQLiteStore(tmp_path).load_session("sess_old") or {}
    assert (session["title"], session["toolset_id"]) == ("Kept", None)
