"""A thinking model's working goes back with the tool calls it led to.

One provider refuses a request (HTTP 400) whose earlier tool call came back without
its ``reasoning_content``, and Moonshot's K3 models ask for the same. Every other
provider is sent what it was sent before, and a parked turn holds the working
only until it continues: keeping it is the owner's choice (Settings → Privacy).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from raiker.models.contracts import ModelMessage, ModelRequest, ModelResponse, ToolCallProposal
from raiker.models.factory import ModelProviderFactory
from raiker.models.registry import ModelProfileRegistry, profile_with_model
from raiker.runtime.turn_suspension import deserialize_messages, serialize_messages
from raiker.storage.sqlite import SQLiteStore
from tests.test_turn_resume_after_approval import (
    ScriptedRouter,
    _all_suspended,
    _envelope,
    _identity_for,
    _orchestrator,
    _write_call,
)

THOUGHT = "The report is missing, so I will write it."


def _call(call_id: str) -> ToolCallProposal:
    return ToolCallProposal(call_id=call_id, tool_name="read_file", arguments={"path": "a.md"})


def _result(call_id: str) -> ModelMessage:
    return ModelMessage("tool", "{}", name="read_file", tool_call_id=call_id)


def _sent(profile_id: str, messages: list[ModelMessage]) -> list[dict[str, Any]]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})

    profile = profile_with_model(ModelProfileRegistry.load().resolve_profile_id(profile_id), "some-model")

    provider = ModelProviderFactory(
        allow_hosted_provider=True,
        allow_policy_gated_provider=True,
        connection={"api_key": "sk-test"},
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    ).create(profile)
    asyncio.run(provider.chat(ModelRequest(profile_id, provider.provider, "some-model", messages)))
    sent: list[dict[str, Any]] = seen[0]["messages"]
    return sent


@pytest.mark.parametrize("profile_id", ["deepseek-hosted", "moonshot-hosted"])
def test_the_working_goes_back_beside_the_call_it_led_to(profile_id: str) -> None:
    sent = _sent(profile_id, [
        ModelMessage("user", "Read it."),
        ModelMessage("assistant", "", tool_calls=(_call("c1"),), reasoning=THOUGHT),
        _result("c1"),
        # The rest of the same batch, after a decision: the same working led to it.
        ModelMessage("assistant", "", tool_calls=(_call("c2"),)),
        _result("c2"),
    ])
    assert [message.get("reasoning_content") for message in sent] == [None, THOUGHT, None, THOUGHT, None]


def test_one_turns_working_is_never_given_to_another() -> None:
    sent = _sent("deepseek-hosted", [
        ModelMessage("user", "Read it."),
        ModelMessage("assistant", "", tool_calls=(_call("c1"),), reasoning=THOUGHT),
        _result("c1"),
        ModelMessage("user", "And again."),
        ModelMessage("assistant", "", tool_calls=(_call("c2"),)),
        _result("c2"),
    ])
    # Present, because a missing field is what is refused, and empty.
    assert sent[4]["reasoning_content"] == ""


def test_a_provider_that_did_not_ask_for_it_is_sent_nothing_new() -> None:
    messages = [
        ModelMessage("user", "Read it."),
        ModelMessage("assistant", "", tool_calls=(_call("c1"),), reasoning=THOUGHT),
        _result("c1"),
    ]
    assert THOUGHT not in json.dumps(_sent("groq-hosted", messages))
    quiet = [messages[0], ModelMessage("assistant", "", tool_calls=(_call("c1"),)), messages[2]]
    assert "reasoning_content" not in json.dumps(_sent("deepseek-hosted", quiet))


def test_it_survives_being_parked() -> None:
    message = ModelMessage("assistant", "", tool_calls=(_call("c1"),), reasoning=THOUGHT)
    assert deserialize_messages(serialize_messages([message])) == [message]


def _run(tmp_path: Path, provider: str, responses: list[ModelResponse]) -> tuple[ScriptedRouter, SQLiteStore]:
    router = ScriptedRouter(responses)
    orchestrator = _orchestrator(tmp_path, router)
    orchestrator.default_provider = (provider, "some-model")
    envelope = _envelope("Write the report.")
    store = orchestrator.tool_broker.store
    assert store is not None
    store.create_session(envelope.session_id, str(tmp_path))
    store.insert_turn(envelope.session_id, envelope.turn_id, envelope.prompt.text)
    asyncio.run(orchestrator.ahandle(envelope, identity=_identity_for(tmp_path, orchestrator, envelope)))
    return router, store


def test_the_next_model_call_in_a_turn_has_it(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("hello", encoding="utf-8")
    router, _ = _run(tmp_path, "deepseek", [
        ModelResponse(text="", tool_calls=[_call("c1")], reasoning=THOUGHT),
        ModelResponse(text="It says hello."),
    ])
    called = [message for message in router.seen_messages[-1] if message.tool_calls]
    assert [message.reasoning for message in called] == [THOUGHT]


def test_a_parked_turn_holds_it_only_until_it_continues(tmp_path: Path) -> None:
    parked = [ModelResponse(text="", tool_calls=[_write_call()], reasoning=THOUGHT)]
    _, store = _run(tmp_path, "deepseek", parked)
    (row,) = _all_suspended(store)
    assert THOUGHT in row["messages_json"]
    assert store.claim_suspended_turn(row["approval_id"])
    store.finalize_suspended_turn(row["approval_id"], status="resumed")
    (row,) = _all_suspended(store)
    assert row["status"] == "resumed"
    assert THOUGHT not in row["messages_json"]
    assert "call_write" in row["messages_json"]


def test_a_parked_turn_on_another_provider_never_stores_it(tmp_path: Path) -> None:
    _, store = _run(tmp_path, "ollama", [ModelResponse(text="", tool_calls=[_write_call()], reasoning=THOUGHT)])
    (row,) = _all_suspended(store)
    assert THOUGHT not in row["messages_json"]
