"""Keep a tool call a model wrote as text out of the streamed answer.

A local model that does not call tools natively (Qwen 2.5 Coder 7B on Ollama,
2026-12-05) writes the call as its whole reply instead:
``{"name": "memory_reflect", "arguments": {...}}``. The provider reads that
text as the call it meant once the reply ends (BD-5), but it had already
streamed every character as answer text, so the owner saw the literal JSON
beside the tool receipt and the cited answer.

:class:`TextCallHoldback` sits between the stream and the consumer. Text is
passed through at once until it reaches something that could be the start of a
text tool call — a ``{`` that may open a JSON object, or a fence
that may be ```` ```raiker: ```` or ```` ```json ````. From there it holds back,
and releases the held text the moment it can no longer be a call. When the
reply ends, a held call is dropped only if the provider read a call from the
reply; anything else is released, so a reply that is meant to be JSON still
reaches the owner, only not character by character.

A candidate that closes and parses as a call on its own is not dropped there
and then: whether the reply *is* a call is the provider's decision over the
whole text (two JSON objects in one reply are not a call to it). From the first
such candidate everything is parked until :meth:`finish` hears that verdict.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence

from raiker.models.providers.llama_cpp_server import _ANSWER_BLOCKS, _parse_text_json_tool_calls

_FENCE = "```"
_FENCE_LANGS = ("raiker", "json", "")


def _object_viable(held: str) -> bool:
    """Could *held* (starting at ``{``) still turn out to be a tool call object?"""
    body = held[1:].lstrip()
    # The provider accepts JSON keys in any order.
    return not body or body.startswith('"')


def _fence_viable(held: str) -> bool:
    """Could *held* (starting at a backtick) still turn out to be a fenced call?"""
    if len(held) < len(_FENCE):
        return _FENCE.startswith(held)
    if not held.startswith(_FENCE):
        return False
    rest = held[len(_FENCE) :]
    newline = rest.find("\n")
    lang = rest if newline == -1 else rest[:newline]
    if lang.startswith("raiker"):
        # ```raiker:table and the other typed answer blocks are answers, never
        # calls, so they stream as usual once their name is written out.
        named = re.match(r"raiker:([a-z][a-z0-9_]*)[^a-z0-9_]", rest)
        return named is None or named.group(1) not in _ANSWER_BLOCKS
    if newline == -1:
        return any(candidate.startswith(lang.rstrip(" \t\r")) for candidate in _FENCE_LANGS)
    if lang.strip() not in {"json", ""}:
        return False
    body = rest[newline + 1 :].lstrip()
    return body == "" or (body.startswith("{") and _object_viable(body))


def _viable(held: str) -> bool:
    return _object_viable(held) if held.startswith("{") else _fence_viable(held)


def _complete(held: str) -> int | None:
    """The length of the candidate at the start of *held* once it has closed, else None."""
    if held.startswith("{"):
        try:
            _value, end = json.JSONDecoder().raw_decode(held)
        except json.JSONDecodeError:
            return None
        return end
    close = held.find(_FENCE, len(_FENCE))
    return None if close == -1 else close + len(_FENCE)


class TextCallHoldback:
    """Pass answer text through, holding back only what could be a text tool call."""

    def __init__(self) -> None:
        self._text = ""
        self._released = 0
        self._held_from: int | None = None
        #: Where parked text starts: a closed candidate that parsed as a call.
        self._parked_from: int | None = None

    def feed(self, chunk: str) -> str:
        """Add *chunk*; return the text that can be shown now."""
        self._text += chunk
        if self._parked_from is not None:
            return ""
        out: list[str] = []
        while True:
            if self._held_from is None:
                start = self._next_candidate(self._released)
                if start is None:
                    out.append(self._text[self._released :])
                    self._released = len(self._text)
                    break
                out.append(self._text[self._released : start])
                self._released = start
                self._held_from = start
            held = self._text[self._held_from :]
            if _viable(held):
                length = _complete(held)
                if length is None:
                    break
                # The candidate closed. One that reads as a call parks the rest
                # of the reply until the provider decides; anything else is
                # shown, and the text after it is looked at afresh.
                segment = held[:length]
                if _parse_text_json_tool_calls(segment):
                    self._parked_from = self._held_from
                    self._held_from = None
                    break
                out.append(segment)
                self._released = self._held_from + length
                self._held_from = None
                continue
            # Not a call after all: release the opening character and look again
            # after it, so a later candidate in the same chunk is still caught.
            out.append(self._text[self._held_from])
            self._released = self._held_from + 1
            self._held_from = None
        return "".join(out)

    def finish(self, spans: Sequence[tuple[int, int]] = ()) -> str:
        """Release the held text, omitting only ranges selected by the provider."""
        index = self._released
        parts: list[str] = []
        for start, end in spans:
            if end <= index:
                continue
            parts.append(self._text[index : max(index, start)])
            index = end
        parts.append(self._text[index:])
        self._parked_from = None
        self._held_from = None
        self._released = len(self._text)
        return "".join(parts)

    @property
    def text(self) -> str:
        """Everything the model wrote, held or not — what the call parser reads."""
        return self._text

    def _next_candidate(self, offset: int) -> int | None:
        positions = [p for p in (self._text.find("{", offset), self._text.find("`", offset)) if p != -1]
        return min(positions) if positions else None
