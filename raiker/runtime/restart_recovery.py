"""Review item 8 — settle Chat and Build work a host restart cut off.

A turn runs inside the host process. When the host stops mid-turn, the turn row
stays ``running`` with nothing advancing it, and an approved action the turn
had claimed (``executing``) may or may not have taken effect. Tasks, channel
deliveries, Apply and model operations already settle on boot; this pass does
the same for turns and claimed approvals, before the first request is served.

Nothing is replayed. An action whose outcome is unknown is said to be unknown,
with what to check, and the owner chooses whether to run it again (Retry on the
turn is the safe resume: it asks again as a new, linked turn and passes every
gate afresh).
"""

from __future__ import annotations

from typing import TypedDict

from raiker.contracts.ids import utc_now
from raiker.events.types import make_event
from raiker.events.writer import EventLogWriter
from raiker.storage.sqlite import SQLiteStore

INTERRUPTED_TURN_SUMMARY = (
    "Raiker restarted while this turn was running, so it did not finish. "
    "Nothing was retried. Send it again when you are ready."
)
UNKNOWN_ACTION_REASON = (
    "Raiker restarted while this approved action was running. It may or may not have "
    "taken effect: check the result before running it again. It was not retried."
)


UNFINISHED_TURN_SUMMARY = (
    "Raiker hit an internal error while this turn was running ({reason}), so it did "
    "not finish. Nothing was retried. Send it again when you are ready."
)


def settle_unfinished_turn(store: SQLiteStore, turn_id: str, reason: str) -> bool:
    """Settle one turn an error cut off while the host stayed up (E2E-3).

    The restart pass settles turns a dead host left ``running``; this does the
    same for a turn whose handler raised (out of memory, say) in a host that
    lives on, so the turn does not read as running until the next restart.
    Only a turn still ``running`` is touched.
    """
    with store.connect() as connection:
        cursor = connection.execute(
            "UPDATE turns SET status = 'failed', completed_at = ?, summary = ? "
            "WHERE turn_id = ? AND status = 'running'",
            (utc_now(), UNFINISHED_TURN_SUMMARY.format(reason=reason), turn_id),
        )
        return bool(cursor.rowcount == 1)


class RecoveryReport(TypedDict):
    turns: list[str]
    approvals: list[str]


def settle_after_restart(store: SQLiteStore) -> RecoveryReport:
    """Settle turns and claimed approvals left in flight. Safe to call twice."""
    writer = EventLogWriter(store)
    now = utc_now()
    turns = [dict(r) for r in store._rows("SELECT turn_id, session_id FROM turns WHERE status = 'running'", ())]
    approvals = [
        dict(r) for r in store._rows(
            "SELECT a.approval_id, t.session_id, t.turn_id FROM approvals a "
            "LEFT JOIN tool_actions t ON t.action_id = a.action_id WHERE a.status = 'executing'", ()
        )
    ]
    settled_turns: list[str] = []
    settled_approvals: list[str] = []
    with store.connect() as connection:
        for row in approvals:
            cursor = connection.execute(
                "UPDATE approvals SET status = 'execution_failed', resolved_at = ? "
                "WHERE approval_id = ? AND status = 'executing'",
                (now, row["approval_id"]),
            )
            if cursor.rowcount == 1:
                settled_approvals.append(str(row["approval_id"]))
        for row in turns:
            cursor = connection.execute(
                "UPDATE turns SET status = 'failed', completed_at = ?, summary = ? "
                "WHERE turn_id = ? AND status = 'running'",
                (now, INTERRUPTED_TURN_SUMMARY, row["turn_id"]),
            )
            if cursor.rowcount == 1:
                settled_turns.append(str(row["turn_id"]))
    for row in approvals:
        if str(row["approval_id"]) in settled_approvals:
            writer.append(make_event(
                session_id=str(row.get("session_id") or "approvals"),
                turn_id=row.get("turn_id"),
                event_type="restart_outcome_unknown",
                actor="restart_recovery",
                payload={"approval_id": row["approval_id"], "reason": UNKNOWN_ACTION_REASON},
            ))
    for row in turns:
        if str(row["turn_id"]) in settled_turns:
            writer.append(make_event(
                session_id=str(row["session_id"]),
                turn_id=str(row["turn_id"]),
                event_type="turn_interrupted_by_restart",
                actor="restart_recovery",
                payload={"reason": INTERRUPTED_TURN_SUMMARY},
            ))
    return {"turns": settled_turns, "approvals": settled_approvals}
