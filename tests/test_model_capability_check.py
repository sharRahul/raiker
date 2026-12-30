"""What a model can do for Build is proved with a random value, never assumed."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from typing import Any

import pytest

from raiker.models import capability_check
from raiker.models.contracts import ModelResponse, ToolCallProposal
from raiker.models.exceptions import ProviderConnectionError
from raiker.storage.sqlite import SQLiteStore


class _Model:
    """Answers as one kind of model does. ``kind`` names the behaviour under test."""

    model = "example"

    def __init__(self, kind: str, provider: str = "ollama") -> None:
        self.kind, self.provider = kind, provider

    async def chat(self, request: Any) -> ModelResponse:
        if self.kind == "offline":
            raise ProviderConnectionError("connection refused")
        last = request.messages[-1]
        if last.role == "tool":
            return ModelResponse(json.loads(last.content).get("text", "no content"))
        if not request.tools:
            return ModelResponse("ready")
        if self.kind == "native":
            return ModelResponse("", [ToolCallProposal("c1", "read_file", {"path": capability_check.CHECK_FILE})])
        if self.kind == "wrong_path":
            return ModelResponse("", [ToolCallProposal("c1", "read_file", {"path": "../secrets"})])
        if self.kind == "as_text":
            return ModelResponse('{"tool": "read_file", "arguments": {}}')
        return ModelResponse("I cannot read files.")

    async def aclose(self) -> None:
        return None


def _run(model: _Model) -> dict[str, Any]:
    profile = SimpleNamespace(profile_id="p", provider=model.provider)
    router = SimpleNamespace(
        _profile=lambda *_: profile, _factory=lambda _: SimpleNamespace(create=lambda _p: model)
    )
    return asyncio.run(capability_check.run(router, "p", "example"))


def test_a_direct_read_never_certifies_tool_calling() -> None:
    seen = _run(_Model("text_only"))
    assert (seen["reachable"], seen["chat"], seen["direct_read"]) == (True, True, True)
    assert seen["native_tools"] == "not_called"


def test_native_tools_need_the_models_own_call_and_the_files_value() -> None:
    assert _run(_Model("native"))["native_tools"] == "verified"
    assert _run(_Model("as_text"))["native_tools"] == "as_text"
    failed = _run(_Model("wrong_path"))
    assert failed["native_tools"] == "failed"
    assert "read failed" in failed["evidence"][-1]


def test_direct_read_is_claimed_only_where_a_turn_can_use_it() -> None:
    assert _run(_Model("native", provider="lm-studio"))["direct_read"] is None


@pytest.mark.parametrize("kind", ["native", "text_only"])
def test_an_unreachable_server_keeps_what_was_proved(tmp_path: Any, kind: str) -> None:
    store = SQLiteStore(tmp_path)
    capability_check.save(store, "owner", "p", "example", _run(_Model(kind)))
    proved = capability_check.load(store, "owner", "p", "example")
    assert proved is not None
    capability_check.save(store, "owner", "p", "example", _run(_Model("offline")))
    after = capability_check.load(store, "owner", "p", "example")
    assert after is not None
    assert after["reachable"] is False
    assert after["reason_code"]
    assert after["native_tools"] == proved["native_tools"]
    assert after["verified_at"] == proved["verified_at"]
    assert capability_check.load(store, "someone-else", "p", "example") is None


def test_a_model_never_tested_claims_nothing() -> None:
    view = capability_check.view("p", "example", None)
    assert view["tested"] is False
    assert view["reachable"] is view["chat"] is view["direct_read"] is view["native_tools"] is None
