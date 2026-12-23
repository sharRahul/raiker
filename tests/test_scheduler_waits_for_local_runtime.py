"""A due run waits for a local model server that has not started yet."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.models import ToolAction, ToolResult
from raiker.events.writer import EventLogWriter
from raiker.models.readiness import (
    ModelReadiness,
    ModelReadinessKey,
    ModelReadinessState,
    ProviderCatalogueProbe,
)
from raiker.storage.sqlite import SQLiteStore
from raiker.tasks.manager import TaskManager
from raiker.tasks.schedule import late_notice
from raiker.tasks.scheduler import LOCAL_RUNTIME_WAIT, TaskScheduler
from raiker.tools.broker import ToolBroker

_OWNER = "principal_owner"
_PROFILE = "ollama-local-openai-compatible"
_DUE = "2020-01-01T09:00:00Z"


class _Host:
    def __init__(self, root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.state = ModelReadinessState.RUNTIME_STOPPED
        self.runs = 0
        bootstrap_owner("owner", "Owner", workspace_root=root)
        self.store = SQLiteStore(root)
        session_id = f"sess_inbox_{_OWNER}"
        self.store.create_session(session_id, str(root))
        self.task_id = (
            TaskManager(self.store, EventLogWriter(self.store))
            .create_task(
                session_id=session_id,
                title="Morning digest",
                objective="Summarise the inbox",
                scheduled_at=_DUE,
                recurrence="daily",
                model_profile=_PROFILE,
                model="qwen3.5:9b",
            )
            .task_id
        )

        async def check(_probe: object, key: ModelReadinessKey) -> ModelReadiness:
            return ModelReadiness(
                key=key, state=self.state, checked_at=None, expires_at=None,
                summary="", reason_code="", remediation="", evidence={},
            )

        async def answer(*_args: object, **_kwargs: object) -> SimpleNamespace:
            self.runs += 1
            return SimpleNamespace(status="completed", message="Done.")

        monkeypatch.setattr(ProviderCatalogueProbe, "check", check)
        monkeypatch.setattr("raiker.tasks.scheduler.AgentGateway.submit_prompt_async", answer)
        self.scheduler = TaskScheduler(root)

    def set_up_model(self) -> None:
        from raiker.models.readiness import ModelReadinessService

        service = ModelReadinessService(self.store, probe=ProviderCatalogueProbe(self.store))
        asyncio.run(service.check_selected(_OWNER, _PROFILE, "qwen3.5:9b"))

    def pass_now(self) -> None:
        with self.store.connect() as connection:
            connection.execute(
                "UPDATE tasks SET scheduled_at = ? WHERE task_id = ? AND status = 'queued'",
                (_DUE, self.task_id),
            )
        asyncio.run(self.scheduler.run_due())


@pytest.fixture()
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Host:
    return _Host(tmp_path, monkeypatch)


def test_a_due_run_waits_and_then_runs_once_the_server_is_up(host: _Host) -> None:
    host.set_up_model()
    asyncio.run(host.scheduler.run_due())
    waiting = host.store.load_task(host.task_id)
    assert waiting is not None
    assert (waiting.status, host.runs, waiting.failed_cycles) == ("queued", 0, 0)
    assert waiting.current_step == "Waiting for Ollama to start"
    assert waiting.schedule_anchor == _DUE
    assert waiting.scheduled_at is not None
    assert waiting.scheduled_at > datetime.now(UTC).isoformat()

    host.state = ModelReadinessState.READY
    host.pass_now()
    after = host.store.load_task(host.task_id)
    assert host.runs == 1
    assert after is not None and after.scheduled_at is not None
    # The wait did not move the routine: its next slot is still at 09:00.
    assert after.scheduled_at.endswith("T09:00:00Z")


def test_the_wait_is_bounded(host: _Host) -> None:
    host.set_up_model()
    asyncio.run(host.scheduler.run_due())
    host.scheduler._waiting_since[host.task_id] -= LOCAL_RUNTIME_WAIT + timedelta(seconds=1)
    host.pass_now()
    assert host.runs == 1


def test_a_model_never_set_up_is_not_waited_for(host: _Host) -> None:
    asyncio.run(host.scheduler.run_due())
    assert host.runs == 1


def test_a_cancelled_or_reclaimed_run_is_not_put_back(host: _Host) -> None:
    claimed = host.store.claim_due_tasks("2030-01-01T00:00:00Z")[0]
    assert not host.store.defer_claimed_task(
        host.task_id, claimed.claim_generation - 1, "2030-01-01T00:00:00Z", "x"
    )
    TaskManager(host.store, EventLogWriter(host.store)).cancel_task(host.task_id, "Stopped")
    assert not host.store.defer_claimed_task(
        host.task_id, claimed.claim_generation, "2030-01-01T00:00:00Z", "x"
    )


@pytest.mark.parametrize(
    ("reason", "shown"),
    [
        ("execution_failed:exit_code:2", "exit_code:2"),
        ("execution_failed:exit_code:-9", "exit_code:-9"),
        ("execution_failed:command_timeout", "runtime_execution_failed"),
    ],
)
def test_a_non_zero_exit_is_named_as_the_commands_own_result(reason: str, shown: str) -> None:
    action = ToolAction("act_1", "shell", {}, risk_level="medium", requires_approval=False)
    result = ToolResult(
        action_id=action.action_id, tool_name="shell", status="failed", output=None,
        error={"type": "runtime_execution_failed", "reason": reason},
        started_at=_DUE, completed_at=_DUE,
    )
    assert ToolBroker._failure_reason(result) == shown


def test_a_run_cancelled_during_the_check_does_not_start(
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    host.set_up_model()
    defer = host.store.__class__.defer_claimed_task

    def cancelled_first(store: SQLiteStore, *args: object) -> bool:
        TaskManager(host.store, EventLogWriter(host.store)).cancel_task(host.task_id, "Stopped")
        return defer(store, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(SQLiteStore, "defer_claimed_task", cancelled_first)
    asyncio.run(host.scheduler.run_due())
    after = host.store.load_task(host.task_id)
    assert host.runs == 0
    assert after is not None and after.status == "cancelled"


def test_a_late_run_says_so_in_its_history_and_delivery(
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[str] = []
    monkeypatch.setattr(TaskScheduler, "_deliver", lambda _self, _task, result: sent.append(result))
    asyncio.run(host.scheduler.run_due())
    from raiker.control.dashboard import DashboardService

    detail = DashboardService(host.store.paths.workspace_root).get_task_detail(host.task_id, user_id=None)
    assert detail is not None
    started = [e.detail for a in detail.attempts for e in a.events if e.event_type == "task_started"]
    assert len(started) == 1 and "days late. It was due at 2020-01-01 09:00 (UTC)." in started[0]
    assert sent == [f"{started[0]}\n\nDone."]


def test_lateness_is_said_in_the_schedules_own_zone() -> None:
    due = "2026-07-01T08:00:00Z"
    at = datetime(2026, 7, 1, 8, 0, tzinfo=UTC)
    assert late_notice(due, at + timedelta(minutes=5), "Europe/London") == ""
    assert late_notice(due, at + timedelta(minutes=14), "Europe/London") == (
        "Started 14 minutes late. It was due at 09:00 (Europe/London)."
    )
    assert late_notice(due, at + timedelta(minutes=61), None).startswith("Started 1 hour late.")
