"""One turn in flight per conversation — the authoritative rule.

Windows on the same conversation coordinate *who shows the composer* with a
browser lease (``web/src/lib/conversationLease.svelte.ts``). That is a hint: it
is advisory, asynchronous, and absent for any client that is not this web app.
Two sends that both reach the gateway would interleave two answers into one
transcript, so the gateway admits one turn per conversation and refuses the
other with ``turn_in_progress`` (review 05 §3).

A claim is held from admission until the turn settles — including a turn whose
page went away and that finishes detached. Release is by the turn that holds
it, so a stale release from an earlier turn cannot free a later one. Nothing is
persisted: a host restart ends every turn this process was running.
"""

from __future__ import annotations

import threading

_lock = threading.Lock()
_held: dict[str, str] = {}

#: The reason code a refused send carries, for the client to follow.
TURN_IN_PROGRESS = "turn_in_progress"


def claim(session_id: str, turn_id: str) -> bool:
    """Admit ``turn_id`` into ``session_id``; False when another turn holds it."""
    with _lock:
        holder = _held.get(session_id)
        if holder is not None and holder != turn_id:
            return False
        _held[session_id] = turn_id
        return True


def release(session_id: str, turn_id: str) -> None:
    """Free the conversation, only if ``turn_id`` is the one holding it."""
    with _lock:
        if _held.get(session_id) == turn_id:
            del _held[session_id]


def holder(session_id: str) -> str | None:
    with _lock:
        return _held.get(session_id)


def reset() -> None:
    """Tests only."""
    with _lock:
        _held.clear()
