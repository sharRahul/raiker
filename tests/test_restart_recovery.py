"""Review item 8 — a restart settles cut-off turns and claimed actions, explained, never replayed."""

from __future__ import annotations

from pathlib import Path

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.runtime.restart_recovery import INTERRUPTED_TURN_SUMMARY, settle_after_restart
from raiker.storage.sqlite import SQLiteStore
from tests.factories import tool_action


def _store(tmp_path: Path) -> SQLiteStore:
    (tmp_path / "config").mkdir(exist_ok=True)
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    store = SQLiteStore(tmp_path)
    store.create_session("sess_a", str(tmp_path))
    return store


def _events(store: SQLiteStore, kind: str) -> list[dict[str, object]]:
    return [dict(r) for r in store._rows("SELECT * FROM events_index WHERE event_type = ?", (kind,))]


def test_a_running_turn_is_settled_as_failed_with_its_reason(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.insert_turn("sess_a", "turn_live", "do it")
    store.insert_turn("sess_a", "turn_done", "done")
    store.complete_turn("turn_done", "completed", "fine")

    report = settle_after_restart(store)

    assert report["turns"] == ["turn_live"]
    live = store.load_turn("turn_live")
    assert live is not None and live["status"] == "failed" and live["summary"] == INTERRUPTED_TURN_SUMMARY
    done = store.load_turn("turn_done")
    assert done is not None and done["status"] == "completed"
    assert len(_events(store, "turn_interrupted_by_restart")) == 1
    # A second boot settles nothing more.
    assert settle_after_restart(store) == {"turns": [], "approvals": []}


def test_a_claimed_action_is_settled_unknown_and_not_replayed(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.insert_tool_action(
        tool_action("write_file", {"path": "a.md"}, action_id="act_1", risk_level="medium", requires_approval=True),
        session_id="sess_a", turn_id=None, status="approval_required",
    )
    store.insert_approval("appr_1", "act_1", ttl_hours=24.0)
    assert store.claim_approval_for_execution("appr_1")

    report = settle_after_restart(store)

    assert report["approvals"] == ["appr_1"]
    row = store._rows("SELECT status FROM approvals WHERE approval_id = 'appr_1'", ())[0]
    assert row["status"] == "execution_failed"
    # It cannot be claimed and run again on its own.
    assert store.claim_approval_for_execution("appr_1") is False
    assert len(_events(store, "restart_outcome_unknown")) == 1


def test_a_turn_cut_off_in_a_live_host_is_settled_once(tmp_path: Path) -> None:
    """E2E-3 — out of memory in a host that lives on leaves no turn reading as running."""
    from raiker.runtime.restart_recovery import settle_unfinished_turn

    store = _store(tmp_path)
    store.insert_turn("sess_a", "turn_oom", "big answer")
    store.insert_turn("sess_a", "turn_done", "done")
    store.complete_turn("turn_done", "completed", "fine")

    assert settle_unfinished_turn(store, "turn_oom", "out of memory") is True
    row = store.load_turn("turn_oom")
    assert row is not None and row["status"] == "failed" and "out of memory" in str(row["summary"])
    # A finished turn is never rewritten, and a second call changes nothing.
    assert settle_unfinished_turn(store, "turn_done", "out of memory") is False
    assert settle_unfinished_turn(store, "turn_oom", "again") is False
    done = store.load_turn("turn_done")
    assert done is not None and done["status"] == "completed"
