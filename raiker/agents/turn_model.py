"""The model the current turn is answering with, for a subagent that inherits it.

Set by the orchestrator around each tool call. ``asyncio.to_thread`` copies
context variables, so the broker's worker thread reads the turn's own value and
no other turn's.
"""

from __future__ import annotations

from contextvars import ContextVar

current_turn_model: ContextVar[tuple[str, str] | None] = ContextVar(
    "current_turn_model", default=None
)
