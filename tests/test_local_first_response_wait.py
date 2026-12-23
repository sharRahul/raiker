"""A model on this machine may load before it answers; a stalled answer still ends."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable

import pytest

from raiker.models.contracts import ModelCapabilities, ModelMessage, ModelRequest
from raiker.models.exceptions import ModelProviderError
from raiker.models.providers import openai_compatible
from raiker.models.providers.openai_compatible import AsyncOpenAICompatibleProvider

LIMIT = 0.3
REQUEST = ModelRequest(profile_id="p", provider="local", messages=[ModelMessage(role="user", content="hi")], model="m")


def _provider(provider: str, endpoint: str, model: str = "m") -> AsyncOpenAICompatibleProvider:
    return AsyncOpenAICompatibleProvider(
        profile_id="p", provider=provider, model=model, endpoint=endpoint,
        capabilities=ModelCapabilities(supports_streaming=True), timeout=LIMIT,
    )


def _line(provider: str, text: str, *, done: bool = False) -> bytes:
    if provider == "ollama":
        return json.dumps({"message": {"content": text}, "done": done}).encode() + b"\n"
    choice = {"delta": {"content": text}, "finish_reason": "stop" if done else None}
    tail = b"data: [DONE]\n\n" if done else b""
    return b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n" + tail


async def _served(
    provider: str, before: float, between: float, use: Callable[[str], Awaitable[None]]
) -> None:
    """A loopback server silent for *before* seconds, then for *between* mid-answer."""

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        show = b"/api/show" in head
        if not show:
            await asyncio.sleep(before)
        writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
        if show:
            writer.write(b"{}")
        else:
            writer.write(_line(provider, "one "))
            await writer.drain()
            await asyncio.sleep(between)
            writer.write(_line(provider, "two", done=True))
        writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", 0)
    async with server:
        await use(f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/v1")


async def _text(events: AsyncIterator[object]) -> str:
    return "".join([getattr(event, "text_delta", None) or "" async for event in events])


@pytest.mark.parametrize("provider", ["ollama", "lm-studio"])
def test_a_slow_first_answer_from_this_machine_is_waited_for(provider: str) -> None:
    async def use(endpoint: str) -> None:
        adapter = _provider(provider, endpoint)
        assert await _text(adapter.stream_chat(REQUEST)) == "one two"
        await adapter.aclose()

    asyncio.run(_served(provider, LIMIT * 3, 0, use))


@pytest.mark.parametrize("provider", ["ollama", "lm-studio"])
def test_an_answer_that_stalls_after_it_began_still_times_out(provider: str) -> None:
    async def use(endpoint: str) -> None:
        adapter = _provider(provider, endpoint)
        with pytest.raises(ModelProviderError, match="provider_timeout"):
            await _text(adapter.stream_chat(REQUEST))
        await adapter.aclose()

    asyncio.run(_served(provider, 0, LIMIT * 6, use))


@pytest.mark.parametrize(
    ("endpoint", "model", "waits"),
    [
        ("http://127.0.0.1:11434/v1", "qwen3.5:9b", True),
        ("http://localhost:1234/v1", "local", True),
        ("http://127.0.0.1:11434/v1", "qwen3.5:397b-cloud", False),
        ("http://192.168.1.5:11434/v1", "qwen3.5:9b", False),
        ("https://api.example.com/v1", "hosted", False),
    ],
)
def test_only_a_model_run_here_gets_the_longer_wait(endpoint: str, model: str, waits: bool) -> None:
    adapter = _provider("openai-compatible", endpoint, model)
    limits = adapter._chat_timeout(ModelRequest(profile_id="p", provider="local", messages=REQUEST.messages, model=model))
    assert limits.read == (openai_compatible.LOCAL_FIRST_RESPONSE_SECONDS if waits else LIMIT)
    assert limits.connect == LIMIT
