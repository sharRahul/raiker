"""Notice a model reply that has stopped going anywhere.

Two failures of small reasoning models, both measured on Qwen 3.5 9B through LM
Studio on 2026-12-29:

* **It repeats itself.** One reply wrote the same two sentences for 24,000
  characters of reasoning. Nothing but the output limit would have ended it, and
  that is many minutes away on a laptop.
* **It answers in its reasoning.** The reply ends normally with no answer and no
  tool call, because "Done." was written where only the model can see it. Asking
  again with the same conversation gives the same reply.

The guard reads the text as it streams, so a repeating reply is closed, which
also stops a local server from generating. :func:`nudge` is what the turn then
says, so the next request is not the same one again.
"""

from __future__ import annotations

from collections import deque

#: The longest passage whose exact repetition is looked for: a whole plan with
#: its code block, which the same model wrote 560 characters at a time.
_MAX_PERIOD = 2_000
#: How many times in a row a passage has to be written, and at least how much.
_REPEATS = 4
_REASONING_SPAN = 1_600
#: An answer may hold a long rule or rows of zeros, so short passages need far
#: more; nobody writes a paragraph four times over on purpose.
_ANSWER_SPAN = 6_000
_PARAGRAPH = 200
_ANSWER_PARAGRAPH_SPAN = 2_400
#: Reasoning that keeps using the same few lines, reworded slightly now and then.
_LINES = 60
_DISTINCT_LINES = 6
_CHECK_EVERY = 200
#: How much of the model's own reasoning a nudge gives back to it.
_QUOTED_REASONING = 1_200


def _is_periodic(text: str, period: int) -> bool:
    return text[period:] == text[:-period]


def _repeats(tail: str, *, reasoning: bool) -> bool:
    """Whether *tail* ends in one passage written over and over."""
    least = _REASONING_SPAN if reasoning else _ANSWER_PARAGRAPH_SPAN
    for period in range(1, _MAX_PERIOD + 1):
        span = max(least, _REPEATS * period)
        if len(tail) < span:
            return False
        if tail[-1] != tail[-1 - period] or not _is_periodic(tail[-span:], period):
            continue
        # The shortest passage decides: a rule of dashes also repeats every 200.
        return (
            reasoning
            or period >= _PARAGRAPH
            or (len(tail) >= _ANSWER_SPAN and _is_periodic(tail[-_ANSWER_SPAN:], period))
        )
    return False


class RepetitionGuard:
    """Fed one kind of streamed text; says when it has started going in circles."""

    def __init__(self, *, reasoning: bool) -> None:
        self._reasoning = reasoning
        self._tail = ""
        self._line = ""
        self._lines: deque[str] = deque(maxlen=_LINES)
        self._unchecked = 0

    def feed(self, text: str) -> bool:
        self._tail = (self._tail + text)[-_REPEATS * _MAX_PERIOD :]
        self._unchecked += len(text)
        if self._reasoning:
            *finished, self._line = (self._line + text).split("\n")
            self._lines.extend(line.strip() for line in finished if line.strip())
        if self._unchecked < _CHECK_EVERY:
            return False
        self._unchecked = 0
        if len(self._lines) == _LINES and len(set(self._lines)) <= _DISTINCT_LINES:
            return True
        return len(self._tail) >= _REASONING_SPAN and _repeats(self._tail, reasoning=self._reasoning)


UNREADABLE_CALL_NUDGE = (
    "Your last tool call was not written correctly, so it could not be read and nothing ran. "
    "Make that call again with every argument complete, or write the answer. "
    "Do not mention this message."
)


def nudge(reasoning: str, *, repeated: bool) -> str:
    """What the turn says to a model whose last reply had nothing in it to use."""
    if repeated:
        return (
            "Raiker stopped your last reply because it repeated itself. Do not plan again. "
            "Take the next step now: make one tool call, or write the answer. "
            "Do not mention this message."
        )
    thought = reasoning.strip()[-_QUOTED_REASONING:]
    return (
        "Your last reply had only private reasoning, so the owner saw nothing and nothing ran. "
        "If a step is left, make that tool call now; otherwise write the answer. "
        "Do not mention this message."
        + (f"\n\nYour reasoning ended with:\n{thought}" if thought else "")
    )
