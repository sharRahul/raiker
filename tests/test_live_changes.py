"""The Goals/Tasks/Routines change feed: fingerprints move only when rows do."""

from __future__ import annotations

import sqlite3

from raiker.api.routes_live import topic_versions
from raiker.storage.migrations import _live_topic_revisions_sql


def _db() -> sqlite3.Connection:
    connection = sqlite3.connect(":memory:")
    connection.executescript(
        """
        CREATE TABLE tasks (task_id TEXT, status TEXT, updated_at TEXT, progress_percent INTEGER,
          scheduled_at TEXT, schedule_anchor TEXT, delivery_state TEXT);
        CREATE TABLE goals (id TEXT);
        CREATE TABLE goal_events (id TEXT);
        CREATE TABLE goal_steps (id TEXT);
        CREATE TABLE goal_criteria (id TEXT);
        CREATE TABLE hosted_routines (id TEXT);
        CREATE TABLE scheduled_routines (id TEXT);
        CREATE TABLE routine_deliveries (id TEXT);
        """
    )
    connection.executescript(_live_topic_revisions_sql())
    return connection


def test_a_changed_task_moves_only_the_tasks_version() -> None:
    connection = _db()
    before = topic_versions(connection)
    connection.execute("INSERT INTO tasks (task_id, status, updated_at) VALUES ('t1', 'queued', '2026-12-13T10:00:00')")
    after = topic_versions(connection)
    assert after["tasks"] != before["tasks"]
    assert after["goals"] == before["goals"]
    assert after["routines"] == before["routines"]
    # A status change with no new timestamp still counts.
    connection.execute("UPDATE tasks SET progress_percent = 10")
    mid = topic_versions(connection)["tasks"]
    assert mid != after["tasks"]
    connection.execute("UPDATE tasks SET progress_percent = 20")
    assert topic_versions(connection)["tasks"] != mid


def test_rolled_back_writes_do_not_move_versions() -> None:
    connection = _db()
    before = topic_versions(connection)
    connection.execute("INSERT INTO goals VALUES ('g1')")
    assert topic_versions(connection)["goals"] != before["goals"]
    connection.rollback()
    assert topic_versions(connection) == before


def test_a_schedule_change_moves_the_routines_version() -> None:
    connection = _db()
    connection.execute("INSERT INTO tasks (task_id, schedule_anchor) VALUES ('t1', '2026-12-13T09:00')")
    before = topic_versions(connection)["routines"]
    connection.execute("UPDATE tasks SET delivery_state = 'failed'")
    assert topic_versions(connection)["routines"] != before


def test_reading_versions_does_not_modify_them() -> None:
    connection = _db()
    connection.row_factory = sqlite3.Row
    connection.execute("INSERT INTO goal_criteria VALUES ('c1')")
    versions = topic_versions(connection)
    assert versions == topic_versions(connection)
    assert versions == {"tasks": "0", "goals": "1", "routines": "0"}
