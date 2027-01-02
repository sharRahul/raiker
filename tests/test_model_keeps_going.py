"""A model that repeats itself, or answers in its reasoning, does not end the turn.

Both were measured on Qwen 3.5 9B through LM Studio: one reply wrote the same
two sentences for 24,000 characters, and others ended normally with the answer
in the reasoning and nothing for the owner.
"""

from __future__ import annotations

import asyncio
import random
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from raiker.models.contracts import UNREADABLE_CALL, ModelResponse, ModelStreamEvent
from raiker.runtime.orchestrator import (
    MAX_EMPTY_REPLIES,
    REPEATED_ANSWER_CUT_OFF,
    UNREADABLE_CALL_FAILED,
)
from raiker.runtime.reply_guard import RepetitionGuard, nudge
from tests.test_model_tool_call_loop import FakeRouter, _envelope, _events, _handle, _orchestrator

LOOP = "Step 3: Read stats.py to see the code.\nStep 4: Fix the bug.\n\n"
DONE = ModelResponse(text="All done.", finish_reason="stop")


def _tripped(guard: RepetitionGuard, text: str) -> int | None:
    for start in range(0, len(text), 5):
        if guard.feed(text[start : start + 5]):
            return start
    return None


def test_a_loop_is_noticed_early() -> None:
    at = _tripped(RepetitionGuard(reasoning=True), "Let me think about the average.\n" + LOOP * 200)
    assert at is not None and at < 2_500


def test_a_loop_that_varies_a_little_is_noticed_too() -> None:
    lines = ["I should push.", "Wait, the push failed.", "Let me ask the owner."]
    order = random.Random(1)
    text = "".join(f"{order.choice(lines)}\n" for _ in range(200))
    assert _tripped(RepetitionGuard(reasoning=True), text) is not None


def test_a_whole_plan_written_again_and_again_is_noticed() -> None:
    """The second live loop: 560 characters with a code block, for over three minutes."""
    plan = (
        "Actually, I realize I should first apply the fix, then run the tests.\n\n"
        "Let me apply the fix using `edit_file`.\n\n```\npath: raiker-t08-throwaway/stats.py\n"
        "old_text: def average(values):\n    return sum(values) / (len(values) + 1)\n"
        "new_text: def average(values):\n    return sum(values) / len(values)\n```\n\n"
        "This will fix the bug.\n\nNow let me run the tests to verify the fix works.\n\n"
        "```\npython -m pytest raiker-t08-throwaway/\n```\n\nLet me try that.\n\n"
    )
    assert len(plan) > 400
    for reasoning in (True, False):
        at = _tripped(RepetitionGuard(reasoning=reasoning), plan * 20)
        assert at is not None and at < 6 * len(plan)


def test_long_honest_text_is_left_alone() -> None:
    reasoning = "".join(f"Check {n}: row {n * 7} holds {n * n}, which is as expected.\n" for n in range(400))
    assert _tripped(RepetitionGuard(reasoning=True), reasoning) is None
    # An answer may hold a wide rule or a block of zeros.
    answer = "Result\n" + "-" * 3_000 + "\n" + "0, " * 1_500 + "\nEnd"
    assert _tripped(RepetitionGuard(reasoning=False), answer) is None


def test_a_nudge_gives_the_model_its_own_thought_back() -> None:
    assert "I will answer: 42" in nudge("x" * 5_000 + "I will answer: 42", repeated=False)
    assert "x" * 100 not in nudge("x" * 5_000, repeated=True)


class StreamRouter(FakeRouter):
    """Each reply is (kind, text) pieces; records which streams were closed early."""

    def __init__(self, replies: list[list[tuple[str, str]]]) -> None:
        super().__init__([DONE])
        self.replies = replies
        self.pieces_sent: list[int] = []
        self.closed: list[bool] = []

    async def astream(
        self, provider: str, model: str, messages: Sequence[Any], tools: Any = None, *args: Any, **kw: Any
    ) -> AsyncIterator[ModelStreamEvent]:
        reply = self.replies[min(self.calls, len(self.replies) - 1)]
        index = self.calls
        self.calls += 1
        self.seen_messages.append(list(messages))
        self.pieces_sent.append(0)
        self.closed.append(True)
        for kind, text in reply:
            self.pieces_sent[index] += 1
            if kind == "unreadable":
                break
            if kind == "reasoning":
                yield ModelStreamEvent(event_type="reasoning_delta", reasoning_delta=text)
            else:
                yield ModelStreamEvent(event_type="text_delta", text_delta=text)
            await asyncio.sleep(0)
        self.closed[index] = False
        unreadable = bool(reply) and reply[-1][0] == "unreadable"
        yield ModelStreamEvent(event_type="finish", finish_reason=UNREADABLE_CALL if unreadable else "stop")


def test_a_repeating_reply_is_stopped_and_the_turn_goes_on(tmp_path: Path) -> None:
    router = StreamRouter([[("reasoning", LOOP)] * 500, [("text", "All done.")]])
    orchestrator = _orchestrator(tmp_path, router)
    envelope = _envelope("fix it")
    response = _handle(orchestrator, envelope)
    assert response.status == "completed" and response.message == "All done."
    assert router.closed[0] and router.pieces_sent[0] < 60
    assert "repeated itself" in router.seen_messages[1][-1].content
    assert "model_reply_stopped" in _events(orchestrator, envelope.session_id)


def test_an_answer_that_starts_repeating_is_kept_and_says_so(tmp_path: Path) -> None:
    router = StreamRouter([[("text", "The answer is 4. ")] * 2_000])
    response = _handle(_orchestrator(tmp_path, router), _envelope("explain"))
    assert response.status == "completed"
    assert response.message.startswith("The answer is 4.")
    assert REPEATED_ANSWER_CUT_OFF in response.message
    assert len(response.message) < 8_000 and router.calls == MAX_EMPTY_REPLIES + 1


def test_a_reply_that_goes_over_a_step_is_told_to_take_it(tmp_path: Path) -> None:
    router = StreamRouter([[("text", "Let me apply the fix. " * 12 + "\n")] * 500, [("text", "All done.")]])
    response = _handle(_orchestrator(tmp_path, router), _envelope("fix it"))
    assert response.status == "completed" and response.message == "All done."
    said, told = router.seen_messages[1][-2:]
    assert said.role == "assistant" and len(said.content) <= 1_200
    assert "repeated itself" in told.content


def test_a_reply_with_only_reasoning_is_asked_for_differently(tmp_path: Path) -> None:
    thought = ModelResponse(text="", finish_reason="stop", reasoning="The user wants: Done.")
    router = FakeRouter([thought, thought, DONE])
    response = _handle(_orchestrator(tmp_path, router), _envelope("say done"))
    assert response.status == "completed" and response.message == "All done."
    asked = router.seen_messages[1][-1]
    assert asked.role == "user" and "The user wants: Done." in asked.content


def test_a_model_that_only_ever_reasons_still_ends(tmp_path: Path) -> None:
    router = FakeRouter([ModelResponse(text="", finish_reason="stop", reasoning="Hmm.")])
    response = _handle(_orchestrator(tmp_path, router), _envelope("say done"))
    assert response.status == "failed" and router.calls == MAX_EMPTY_REPLIES + 1


def test_the_pull_request_link_can_be_opened_and_a_secret_in_one_cannot_hide() -> None:
    from raiker.context.redaction import redact_text

    link = "https://github.com/sharRahul/raiker-t08-throwaway/pull/2"
    assert redact_text(f"Opened {link}.")[0] == f"Opened {link}."
    secret = "A1b2C3d4" * 6
    for text in (
        f"https://github.com/acme/{secret}/pull/2", f"https://github.com/{secret}/x/pull/2",
        f"https://github.com/acme/demo/pull/2/{secret}", f"https://evil.example.com/acme-corporation/demo-app/pull/2/{secret}",
    ):
        assert secret not in redact_text(text)[0]
    token = "ghp_" + "a1B2" * 9
    assert token not in redact_text(f"https://github.com/{token}/demo/pull/2")[0]


def test_a_call_that_could_not_be_read_is_asked_for_again(tmp_path: Path) -> None:
    """Live, after an answered question, this ended the turn as a lost connection."""
    router = StreamRouter([[("text", "Planning."), ("unreadable", "")], [("text", "All done.")]])
    orchestrator = _orchestrator(tmp_path, router)
    envelope = _envelope("plan it")
    response = _handle(orchestrator, envelope)
    assert response.status == "completed"
    assert "Planning." in response.message and response.message.endswith("All done.")
    assert "could not be read" in router.seen_messages[1][-1].content


def test_calls_that_are_never_readable_end_the_turn_and_say_why(tmp_path: Path) -> None:
    router = StreamRouter([[("unreadable", "")]])
    response = _handle(_orchestrator(tmp_path, router), _envelope("plan it"))
    assert response.status == "failed" and response.message == UNREADABLE_CALL_FAILED
    assert router.calls == MAX_EMPTY_REPLIES + 1
