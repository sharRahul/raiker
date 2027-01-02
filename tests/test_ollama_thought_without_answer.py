"""A local model that only thinks is asked once more with thinking off.

2026-12-20 live finding (on the owner's PC): with Raiker's tools offered,
Qwen 3.5 9B on Ollama answered a tool result by thinking ("Let me report what
I found.") and stopping with no answer, in 3 of 3 replays of the captured
request. The same request with ``think: false`` answered in 2 of 2 replays.
Without a fallback, the turn failed with *The model returned no answer after
a retry*.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from raiker.models.contracts import (
    UNREADABLE_CALL,
    ModelCapabilities,
    ModelMessage,
    ModelRequest,
    ToolSpec,
)
from raiker.models.providers import ollama_native
from raiker.models.providers.chat_completions import AsyncOpenAICompatibleProvider

THOUGHT = "The tool returned an empty output. Let me report what I found."
ANSWER = "The repository is clean on main."


def _provider(handler: Any) -> AsyncOpenAICompatibleProvider:
    return AsyncOpenAICompatibleProvider(
        profile_id="local",
        provider="ollama",
        model="qwen3.5:9b",
        endpoint="http://127.0.0.1:11434/v1",
        capabilities=ModelCapabilities(supports_streaming=True, supports_tool_calls=True),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _request() -> ModelRequest:
    return ModelRequest(
        profile_id="local",
        provider="ollama",
        model="qwen3.5:9b",
        messages=[ModelMessage(role="user", content="Call git_status and tell me the result.")],
        tools=[ToolSpec("git_status", "Show git status")],
    )


def _thinking_only_then_answer(bodies: list[dict[str, Any]], *, stream: bool) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/chat":
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        bodies.append(body)
        answered = body.get("think") is False
        if not stream:
            message = {"content": ANSWER, "thinking": ""} if answered else {"content": "", "thinking": THOUGHT}
            return httpx.Response(200, json={"message": message, "done": True, "done_reason": "stop"})
        if answered:
            lines = [{"message": {"content": ANSWER}, "done": False}]
        else:
            lines = [{"message": {"content": "", "thinking": THOUGHT}, "done": False}]
        lines.append({"message": {"content": ""}, "done": True, "done_reason": "stop", "eval_count": 9})
        return httpx.Response(200, text="\n".join(json.dumps(line) for line in lines) + "\n")

    return handler


async def _collect(iterator: AsyncIterator[Any]) -> list[Any]:
    return [event async for event in iterator]


def test_a_streamed_reply_that_only_thought_is_asked_again_without_thinking() -> None:
    bodies: list[dict[str, Any]] = []
    provider = _provider(_thinking_only_then_answer(bodies, stream=True))
    events = asyncio.run(_collect(provider.stream_chat(_request())))
    asyncio.run(provider.aclose())
    shown = "".join(event.text_delta or "" for event in events if event.event_type == "text_delta")
    assert shown == ANSWER
    assert [body.get("think") for body in bodies] == [None, False]
    # One finish for the turn, from the answering request; the thought stays visible.
    assert [event.finish_reason for event in events if event.event_type == "finish"] == ["stop"]
    assert any(event.reasoning_delta == THOUGHT for event in events)


def test_a_reply_that_only_thought_is_asked_again_without_streaming_too() -> None:
    bodies: list[dict[str, Any]] = []
    provider = _provider(_thinking_only_then_answer(bodies, stream=False))
    response = asyncio.run(provider.chat(_request()))
    asyncio.run(provider.aclose())
    assert response.text == ANSWER
    assert THOUGHT in response.reasoning
    assert [body.get("think") for body in bodies] == [None, False]


def test_only_a_reply_with_reasoning_and_nothing_else_is_asked_again() -> None:
    assert ollama_native.thought_without_answer(text="", calls=False, reasoning=THOUGHT, think=None)
    # An answer, a call, no reasoning at all, or a request that already chose: not again.
    assert not ollama_native.thought_without_answer(text=ANSWER, calls=False, reasoning=THOUGHT, think=None)
    assert not ollama_native.thought_without_answer(text="", calls=True, reasoning=THOUGHT, think=None)
    assert not ollama_native.thought_without_answer(text="", calls=False, reasoning="", think=None)
    assert not ollama_native.thought_without_answer(text="", calls=False, reasoning=THOUGHT, think=False)


def test_think_is_sent_only_when_chosen() -> None:
    request = _request()
    def body(think: bool | None = None) -> dict[str, Any]:
        return ollama_native.payload(
            request, model="qwen3.5:9b", stream=True, num_ctx=8192, vision=False, tools=True, think=think
        )

    assert "think" not in body()
    assert body(think=False)["think"] is False


def test_a_call_the_server_could_not_read_is_not_a_lost_connection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/api/chat":
            return httpx.Response(200, json={})
        lines = [
            {"message": {"content": "", "thinking": THOUGHT}, "done": False},
            {"error": "XML syntax error on line 12: unexpected EOF"},
        ]
        return httpx.Response(200, text="\n".join(json.dumps(line) for line in lines) + "\n")

    events = asyncio.run(_collect(_provider(handler).stream_chat(_request())))
    assert events[-1].event_type == "finish" and events[-1].finish_reason == UNREADABLE_CALL
    assert not any(event.event_type == "tool_call_delta" for event in events)
