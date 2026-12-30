"""The newest unfinished turn of each conversation, for a task list's live state."""

from __future__ import annotations

from pathlib import Path

from raiker.storage.sqlite import SQLiteStore


def test_only_the_newest_running_turn_of_the_asked_sessions(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    with store.connect() as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.executemany(
            "INSERT INTO turns (turn_id, session_id, turn_type, status, prompt_text, created_at)"
            " VALUES (?, ?, 'prompt', ?, '', ?)",
            [
                ("old", "one", "running", "2026-01-01T00:00:00Z"),
                ("new", "one", "running", "2026-01-02T00:00:00Z"),
                ("done", "two", "completed", "2026-01-03T00:00:00Z"),
                ("other", "three", "running", "2026-01-04T00:00:00Z"),
            ],
        )
    assert store.running_turns_by_session(["one", "two", "one", "", "it's"]) == {
        "one": ("new", "2026-01-02T00:00:00Z")
    }
    assert store.running_turns_by_session([]) == {}
