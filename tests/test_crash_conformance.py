"""Process-death contracts for the real workspace store, without a model or network."""

from __future__ import annotations

import multiprocessing as mp
import os
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from multiprocessing.connection import Connection
from multiprocessing.synchronize import Event
from pathlib import Path
from typing import Any, cast
from unittest.mock import patch

from raiker.api.app import create_app
from raiker.api.instance_runtime import InstanceRuntime
from raiker.events.writer import EventLogWriter
from raiker.runtime.authority.models import Principal, PrincipalType
from raiker.runtime.authority.router import GovernedAction
from raiker.runtime.executors.channels import ExternalChannelExecutor
from raiker.runtime.restart_recovery import settle_after_restart
from raiker.storage.sqlite import SQLiteStore
from raiker.tasks.manager import TaskManager

_spawn = mp.get_context("spawn")
# A spawned worker re-imports Raiker before its checkpoint; under a loaded
# parallel suite that alone can pass 30 seconds. This bounds only a failing run.
_deadline = 120
_now = "2026-12-14T00:00:00Z"


@contextmanager
def _worker(target: Callable[..., None], *args: object, must_kill: bool = False) -> Iterator[Connection]:
    receiver, sender = _spawn.Pipe(duplex=False)
    process = _spawn.Process(target=target, args=(*args, sender))
    process.start()
    sender.close()
    try:
        # Windows' stubs call this end a PipeConnection; it has the same API.
        yield cast(Connection, cast(Any, receiver))
        if must_kill:
            assert process.is_alive(), "worker exited before the crash checkpoint"
    finally:
        receiver.close()
        if process.is_alive():
            process.kill()
        process.join(_deadline)
        assert not process.is_alive(), "crash worker did not exit"
        process.close()


def _reply(receiver: Connection) -> object:
    assert receiver.poll(_deadline), "crash worker did not reach the checkpoint"
    return receiver.recv()


def _write_turn(workspace: Path, wait: Event, sender: Connection) -> None:
    store = SQLiteStore(workspace)
    store.create_session("sess_crash", str(workspace))
    store.insert_turn("sess_crash", "turn_saved", "Persist this")
    store.complete_turn("turn_saved", "completed", "Acknowledged answer")
    store.insert_turn("sess_crash", "turn_active", "Interrupted by the host stop")
    with store.connect() as connection:
        connection.execute("UPDATE turns SET summary = ? WHERE turn_id = ?", ("Uncommitted", "turn_saved"))
        sender.send("transaction open")
        wait.wait(_deadline * 2)


def _claim(workspace: Path, start: Event, sender: Connection) -> None:
    store = SQLiteStore(workspace)
    store.connect()
    sender.send("ready")
    if start.wait(_deadline):
        sender.send([task.task_id for task in store.claim_due_tasks(_now)])


def _deliver(workspace: Path, journal: Path, wait: Event, sender: Connection) -> None:
    def receive(_url: str, _body: bytes, *, headers: dict[str, str], **_kwargs: object) -> dict[str, object]:
        with journal.open("a", encoding="utf-8") as output:
            output.write(headers["Idempotency-Key"] + "\n")
            output.flush()
            os.fsync(output.fileno())
        sender.send("receiver accepted")
        wait.wait(_deadline * 2)
        raise AssertionError("worker survived the crash checkpoint")

    action = GovernedAction("act_crash", "owner", "tool", "channel_send", {
        "connector_id": "channel.webhook", "text": "Crash fixture",
    })
    owner = Principal("owner", PrincipalType.HUMAN, "Fixture owner")
    pairing = {"channel_type": "webhooks", "delivery_url": "https://receiver.invalid/"}
    with (
        patch("raiker.runtime.executors.channels._enabled_pairing", return_value=pairing),
        patch("raiker.runtime.executors.channels.post_url", side_effect=receive),
    ):
        ExternalChannelExecutor(workspace, SQLiteStore(workspace)).execute(action, owner)


def test_acknowledged_turn_survives_kill_and_uncommitted_update_rolls_back(tmp_path: Path) -> None:
    with _worker(_write_turn, tmp_path, _spawn.Event(), must_kill=True) as child:
        assert _reply(child) == "transaction open"
    store = SQLiteStore(tmp_path)
    saved = store.load_turn("turn_saved")
    assert saved and saved["status"] == "completed" and saved["summary"] == "Acknowledged answer"
    assert settle_after_restart(store)["turns"] == ["turn_active"]
    stopped = store.load_turn("turn_active")
    assert stopped and stopped["status"] == "failed" and stopped["completed_at"]
    assert settle_after_restart(store)["turns"] == []


def test_racing_scheduler_processes_only_claim_the_task_once(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_scheduler", str(tmp_path))
    task = TaskManager(store, EventLogWriter(store)).create_task(
        session_id="sess_scheduler", title="Once", objective="Run once", scheduled_at=_now,
    )
    start = _spawn.Event()
    with _worker(_claim, tmp_path, start) as first, _worker(_claim, tmp_path, start) as second:
        assert _reply(first) == _reply(second) == "ready"
        start.set()
        claims = (_reply(first), _reply(second))
        assert claims in (([], [task.task_id]), ([task.task_id], []))
    claimed = SQLiteStore(tmp_path).load_task(task.task_id)
    assert claimed is not None and claimed.claim_generation == 1


def test_boot_marks_a_send_cut_off_after_receiver_acceptance_unknown(tmp_path: Path) -> None:
    journal = tmp_path / "receiver.log"
    with _worker(_deliver, tmp_path, journal, _spawn.Event(), must_kill=True) as child:
        assert _reply(child) == "receiver accepted"
    store = SQLiteStore(tmp_path)
    queued = store.load_channel_receipt("act_crash")
    assert queued and queued["queued_at"] and queued["delivered_at"] is None
    with patch("raiker.runtime.executors.channels.post_url") as send:
        for _ in range(2):
            InstanceRuntime(create_app(tmp_path))._recover_abandoned_operations()  # noqa: SLF001 - boot recovery seam
        send.assert_not_called()
    assert journal.read_text(encoding="utf-8").splitlines() == ["act_crash"]
    reviewed = store.list_channel_deliveries_to_review()
    assert [(row["receipt_id"], row["reason_code"], row["delivered_at"]) for row in reviewed] == [
        ("act_crash", "delivery_outcome_unknown", None)
    ]
