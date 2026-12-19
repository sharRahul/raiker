"""Fire an observation-only hook event from code that holds only the store.

Used by call sites outside a turn (worktrees, MCP questions). A hook never
blocks the action it is told about, so every failure is swallowed.
"""

from __future__ import annotations

from typing import Any

from raiker.hooks.contracts import HookInput


def observe(
    store: Any,
    event_name: str,
    context: dict[str, Any],
    *,
    session_id: str | None = None,
) -> None:
    from raiker.hooks.factory import dispatcher_for_workspace

    try:
        dispatcher = dispatcher_for_workspace(store)
        if not dispatcher.is_active():
            return
        dispatcher.dispatch(
            HookInput(
                event_name=event_name,
                tool_name=None,
                tool_input={},
                context=context,
                session_id=session_id,
            ),
            session_id=session_id,
            turn_id=None,
        )
    except Exception:  # noqa: BLE001 — observation only
        return
