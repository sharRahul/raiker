"""A tool call a local model writes as text stays out of the streamed answer.

2026-12-05 live finding (T-04): Qwen 2.5 Coder 7B on Ollama writes
``{"name": "memory_reflect", "arguments": {...}}`` as its reply instead of a
native call. Reproduced against the installed model at the provider boundary:
three of three replies were exactly that JSON, with no native call. The
provider read the call, but had streamed the JSON as answer text first.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from raiker.models.contracts import ModelCapabilities, ModelMessage, ModelRequest, ToolSpec
from raiker.models.providers.llama_cpp_server import _parse_text_tool_calls_with_spans
from raiker.models.providers.openai_compatible import AsyncOpenAICompatibleProvider
from raiker.models.providers.text_call_holdback import TextCallHoldback

QWEN_REPLY = '{"name": "memory_reflect", "arguments": {"query": "What is my cat called?"}}'


def _finish(holdback: TextCallHoldback) -> str:
    return holdback.finish([span for _, span in _parse_text_tool_calls_with_spans(holdback.text)])


def _stream(chunks: list[str]) -> str:
    holdback = TextCallHoldback()
    shown = "".join(holdback.feed(chunk) for chunk in chunks)
    return shown + _finish(holdback)


def _chunks(text: str, size: int = 3) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)]


def test_a_call_written_as_the_whole_reply_is_never_shown() -> None:
    holdback = TextCallHoldback()
    assert "".join(holdback.feed(chunk) for chunk in _chunks(QWEN_REPLY)) == ""
    assert _finish(holdback) == ""
    assert holdback.text == QWEN_REPLY


def test_prose_before_the_call_streams_and_the_call_does_not() -> None:
    assert _stream(_chunks("Let me check. " + QWEN_REPLY)) == "Let me check. "


def test_intentional_json_in_a_reply_is_kept() -> None:
    reply = 'Here is the config:\n{"port": 8080, "debug": true}\nDone.'
    holdback = TextCallHoldback()
    shown = "".join(holdback.feed(chunk) for chunk in _chunks(reply))
    # Released as soon as it could no longer be a call, not held to the end.
    assert shown == reply
    assert _finish(holdback) == ""


def test_a_call_shaped_reply_that_did_not_parse_is_released_whole() -> None:
    reply = '{"name": "Miso", "species": "cat"}'
    assert _stream(_chunks(reply)) == reply


def test_code_and_answer_blocks_stream_as_usual() -> None:
    code = "```python\ndef f(x):\n    return {x: 1}\n```\n"
    # A closing fence waits for the next chunk (it could open ```json); nothing else does.
    holdback = TextCallHoldback()
    assert holdback.feed(code) == code[: code.rindex("```")]
    assert holdback.feed("More.") == "```\nMore."
    table = '```raiker:table {"caption": "Q4"}```'
    holdback = TextCallHoldback()
    shown = "".join(holdback.feed(chunk) for chunk in _chunks(table))
    assert shown + _finish(holdback) == table


def test_a_fenced_raiker_call_is_held_and_dropped() -> None:
    fence = "Reading it.\n```raiker:read_file path=a.py```"
    assert _stream(_chunks(fence)) == "Reading it.\n"


def test_held_json_that_is_not_the_call_survives_another_parsed_call() -> None:
    reply = '```raiker:read_file path=a.py```\n{"name": "Miso"}'
    assert _stream(_chunks(reply)) == '\n{"name": "Miso"}'


def test_a_call_shaped_example_survives_a_selected_fenced_call() -> None:
    example = '{"name": "example", "arguments": {}}'
    reply = f"Example: {example}\n```raiker:memory_reflect query=cat```\nDone."
    assert _stream(_chunks(reply)) == f"Example: {example}\n\nDone."


def test_json_call_with_reordered_keys_is_not_streamed() -> None:
    reply = '```json\n{"arguments": {}, "name": "memory_reflect"}\n```'
    assert _stream(_chunks(reply)) == ""


def test_a_standalone_json_call_preserves_adjacent_markdown_fences() -> None:
    code = "```python\npass\n```"
    assert _stream(_chunks(f"{code}\n{QWEN_REPLY}\n{code}")) == f"{code}\n\n{code}"


def _ollama(handler: Any) -> AsyncOpenAICompatibleProvider:
    return AsyncOpenAICompatibleProvider(
        profile_id="local",
        provider="ollama",
        model="qwen2.5-coder:7b",
        endpoint="http://127.0.0.1:11434/v1",
        capabilities=ModelCapabilities(supports_streaming=True, supports_tool_calls=True),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


def _request() -> ModelRequest:
    return ModelRequest(
        profile_id="local",
        provider="ollama",
        model="qwen2.5-coder:7b",
        messages=[ModelMessage(role="user", content="What is my cat called?")],
        tools=[ToolSpec("memory_reflect", "Recall approved memory")],
    )


async def _collect(iterator: AsyncIterator[Any]) -> list[Any]:
    return [event async for event in iterator]


def test_the_ollama_stream_shows_no_json_and_still_proposes_the_call() -> None:
    lines = [json.dumps({"message": {"content": chunk}, "done": False}) for chunk in _chunks(QWEN_REPLY, 7)]
    lines.append(json.dumps({"message": {"content": ""}, "done": True, "done_reason": "stop"}))

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/chat":
            return httpx.Response(200, text="\n".join(lines) + "\n")
        return httpx.Response(200, json={})

    provider = _ollama(handler)
    events = asyncio.run(_collect(provider.stream_chat(_request())))
    shown = "".join(event.text_delta or "" for event in events if event.event_type == "text_delta")
    calls = [event.tool_call_delta for event in events if event.event_type == "tool_call_delta"]
    assert shown == ""
    assert calls and calls[0]["tool_name"] == "memory_reflect"
    assert calls[0]["arguments"] == {"query": "What is my cat called?"}
    asyncio.run(provider.aclose())


def test_the_openai_compatible_stream_shows_no_json_and_still_proposes_the_call() -> None:
    body = "\n\n".join(
        [f"data: {json.dumps({'choices': [{'delta': {'content': chunk}}]})}" for chunk in _chunks(QWEN_REPLY, 9)]
        + ['data: {"choices":[{"delta":{},"finish_reason":"stop"}]}', "data: [DONE]", ""]
    )
    provider = AsyncOpenAICompatibleProvider(
        profile_id="lms",
        provider="lm-studio",
        model="qwen2.5-coder-7b",
        endpoint="http://127.0.0.1:1234/v1",
        capabilities=ModelCapabilities(supports_streaming=True, supports_tool_calls=True),
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body))),
    )
    events = asyncio.run(_collect(provider.stream_chat(_request())))
    shown = "".join(event.text_delta or "" for event in events if event.event_type == "text_delta")
    assert shown == ""
    assert [event.tool_call_delta["tool_name"] for event in events if event.event_type == "tool_call_delta"] == [
        "memory_reflect"
    ]
    assert [event.finish_reason for event in events if event.event_type == "finish"] == ["tool_calls"]
    asyncio.run(provider.aclose())


def test_a_call_shaped_object_is_kept_when_the_reply_is_not_a_call() -> None:
    """Two objects in one reply: the provider reads no call, so neither may vanish."""
    reply = '{"name": "a", "arguments": {}}\n{"name": "b", "arguments": {}}'
    assert _stream(_chunks(reply)) == reply


def test_a_call_the_provider_read_is_dropped_and_the_text_after_it_kept() -> None:
    assert _stream(_chunks('Checking. {"name": "memory_reflect", "arguments": {}} Done.')) == "Checking.  Done."
