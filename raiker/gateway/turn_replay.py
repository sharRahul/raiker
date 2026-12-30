"""Turns that are still running, so a reloaded page can follow them again.

A streamed turn is driven by a task of its own (``_astream_detached``): when
the page that started it reloads, the turn carries on and is persisted, but
until now the page could only see it once it had finished. a reference agent's
desktop reattaches a reloaded window to the run it was watching; Raiker does
the same per conversation.

Each running turn keeps the events it has produced in memory, in order, until
it settles and briefly after, so a reader that arrives late replays what it
missed and then follows the rest live. Only the process that runs the turn has
it; nothing here is persisted — the durable record is still the event log and
the turn's own finalisation.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

from raiker.contracts.streaming import FINAL, LIFECYCLE, StreamEvent

#: How long a finished turn stays readable, for a reload that lands just after it ends.
KEEP_FINISHED_S = 30.0
#: A runaway turn cannot hold more than this many events in memory.
MAX_EVENTS = 20_000
#: The lifecycle event a rejoined reader gets where replayed activity is missing.
REPLAY_GAP = "replay_gap"


def gap_event(dropped: int, *, final: bool) -> StreamEvent:
    """Say how much activity a rejoined reader will not see, and that the answer still follows."""
    return StreamEvent(
        kind=LIFECYCLE,
        event_type=REPLAY_GAP,
        payload={"dropped_events": dropped, "max_events": MAX_EVENTS, "final": final},
    )


@dataclass
class ReplayTurn:
    session_id: str
    turn_id: str
    #: Who answers, as the turn was sent: the persona's name and the exact
    #: model. Either is empty when the turn named none.
    persona: str = ""
    model: str = ""
    events: list[StreamEvent] = field(default_factory=list)
    done: bool = False
    finished_at: float | None = None
    #: The terminal event, kept apart from the capped buffer so a turn that
    #: outran ``MAX_EVENTS`` still ends with its answer for a rejoined reader.
    final: StreamEvent | None = None
    #: Events dropped because the buffer was full. A follower is told.
    dropped: int = 0
    changed: asyncio.Event = field(default_factory=asyncio.Event)

    @property
    def running(self) -> bool:
        """False from the moment the answer exists, though a rejoin may still read it."""
        return not self.done and self.final is None

    def add(self, event: StreamEvent) -> None:
        if event.kind == FINAL:
            self.final = event
        elif len(self.events) < MAX_EVENTS:
            self.events.append(event)
        else:
            self.dropped += 1
        self._wake()

    def close(self) -> None:
        self.done = True
        self.finished_at = time.monotonic()
        self._wake()

    def _wake(self) -> None:
        self.changed.set()
        self.changed = asyncio.Event()

    async def follow(self, after: int = 0) -> AsyncIterator[tuple[int, StreamEvent]]:
        """Yield ``(index, event)`` from ``after`` on, then live until the turn ends.

        The terminal event is always last, at index ``len(events)``, whether or
        not the buffer filled; a turn that ended without one (its finalisation
        raised) simply stops, and the page reloads the saved record.
        """
        index = max(0, after)
        told = False
        while True:
            while index < len(self.events):
                yield index, self.events[index]
                index += 1
            # The buffer filled: what came after it is not replayed. Say so
            # once where the gap starts, and again with the final count just
            # before the answer, so the page can explain the missing activity
            # rather than show a transcript that silently skips it.
            if self.final is None and self.dropped > 0 and not told:
                told = True
                yield len(self.events), gap_event(self.dropped, final=False)
            if self.final is not None:
                if self.dropped > 0:
                    yield len(self.events), gap_event(self.dropped, final=True)
                yield len(self.events), self.final
                return
            if self.done:
                return
            await self.changed.wait()

#: Keyed by (workspace, session): a workspace and its restored copy can be
#: mounted together and share session ids.
_turns: dict[tuple[str, str], ReplayTurn] = {}


def _key(workspace: str | Path | None, session_id: str) -> tuple[str, str]:
    # Resolved, not case-folded: two roots that differ only in case are two
    # workspaces on a case-sensitive filesystem. os.path.normcase folds case
    # only where the filesystem does (Windows).
    where = os.path.normcase(str(Path(workspace).resolve())) if workspace is not None else ""
    return where, session_id


def _prune() -> None:
    now = time.monotonic()
    for key, turn in list(_turns.items()):
        if turn.done and turn.finished_at is not None and now - turn.finished_at > KEEP_FINISHED_S:
            del _turns[key]


def begin(
    session_id: str,
    turn_id: str,
    *,
    workspace: str | Path | None = None,
    persona: str = "",
    model: str = "",
) -> ReplayTurn:
    _prune()
    turn = ReplayTurn(session_id=session_id, turn_id=turn_id, persona=persona, model=model)
    _turns[_key(workspace, session_id)] = turn
    return turn


def current(session_id: str, *, workspace: str | Path | None = None) -> ReplayTurn | None:
    _prune()
    return _turns.get(_key(workspace, session_id))


def running(*, workspace: str | Path | None = None) -> dict[str, ReplayTurn]:
    """Every turn this process is running in ``workspace``, by session."""
    _prune()
    where, _ = _key(workspace, "")
    return {
        session_id: turn
        for (place, session_id), turn in list(_turns.items())
        if place == where and turn.running
    }


def reset() -> None:
    """Tests only."""
    _turns.clear()
