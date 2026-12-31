"""A routine or a channel may answer as a persona, which only ever narrows it."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.contracts.models import AgentResponse
from raiker.gateway.agent_gateway import AgentGateway
from raiker.models.readiness import ModelReadinessService
from raiker.storage.sqlite import SQLiteStore
from raiker.tasks.scheduler import TaskScheduler
from tests.test_channel_sender_routes import HEADERS, TELEGRAM, _update
from tests.test_channel_sender_routes import setup as channel_setup  # noqa: F401
from tests.test_routine_delivery import client, workspace  # noqa: F401

READER = {"name": "Reader", "instructions": "Read, never write.", "tool_ceiling": ["memory"], "color": "green"}


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    seen: list[Any] = []

    async def answer(self: AgentGateway, envelope: Any, *args: Any, **kwargs: Any) -> AgentResponse:
        seen.append(envelope)
        return AgentResponse(
            request_id=envelope.request_id, session_id=envelope.session_id, turn_id=envelope.turn_id,
            status="completed", message="Done.",
        )

    monkeypatch.setattr(AgentGateway, "submit_prompt_async", answer)

    # A model server installed on this computer but not running puts a due run
    # back for a minute. These tests are about the persona, not that wait.
    async def ready(self: TaskScheduler, *args: Any) -> bool:
        return False

    monkeypatch.setattr(TaskScheduler, "_wait_for_local_runtime", ready)
    return seen


def _narrowed(envelope: Any) -> None:
    modes = envelope.options.capability_modes
    assert modes["file_write_execution" if "file_write_execution" in modes else "shell_execution"] == "deny"
    assert set(modes.values()) == {"deny"}
    assert envelope.prompt.metadata["persona"]["name"] == "Reader"


@pytest.fixture()
def routine_model(offline_default_model: None, monkeypatch: pytest.MonkeyPatch) -> None:
    # The scheduler rechecks the chosen model before submitting a routine.
    # Use the same ready observation as the test gateway, independent of Ollama.
    monkeypatch.setattr(ModelReadinessService, "check_selected", ModelReadinessService.require_ready_async)


def test_every_routine_run_is_narrowed_and_its_result_waits_unopened(
    client: TestClient, workspace: Path, monkeypatch: pytest.MonkeyPatch, routine_model: None  # noqa: F811
) -> None:
    seen = _capture(monkeypatch)
    persona = client.post("/api/personas", json=READER).json()
    assert persona["color"] == "green"
    made = client.post("/api/tasks", json={
        "title": "Brief", "description": "Summarise my day.", "persona_id": persona["persona_id"], "recurrence": "daily",
    })
    assert made.status_code == 201, made.text
    task_id = made.json()["task_id"]
    # A persona still in use cannot go: the next run would lose its limits.
    assert client.delete(f"/api/personas/{persona['persona_id']}").status_code == 409

    asyncio.run(TaskScheduler(workspace).run_due())
    assert len(seen) == 1
    _narrowed(seen[0])
    task = next(row for row in client.get("/api/tasks").json() if row["task_id"] == task_id)
    assert (task["persona_id"], task["results_unseen"]) == (persona["persona_id"], 1)
    assert client.post(f"/api/tasks/{task_id}/results-seen").status_code == 200
    task = next(row for row in client.get("/api/tasks").json() if row["task_id"] == task_id)
    assert task["results_unseen"] == 0


def test_a_routine_whose_persona_is_gone_does_not_run_without_it(
    client: TestClient, workspace: Path, monkeypatch: pytest.MonkeyPatch, routine_model: None  # noqa: F811
) -> None:
    seen = _capture(monkeypatch)
    persona = client.post("/api/personas", json=READER).json()
    task_id = client.post("/api/tasks", json={
        "title": "Brief", "description": "Summarise my day.", "persona_id": persona["persona_id"],
    }).json()["task_id"]
    with SQLiteStore(workspace).connect() as connection:
        connection.execute("DELETE FROM personas")
    asyncio.run(TaskScheduler(workspace).run_due())
    assert seen == []
    task = SQLiteStore(workspace).load_task(task_id)
    assert task is not None and task.status == "failed"


def test_an_unknown_persona_creates_no_routine(client: TestClient) -> None:  # noqa: F811
    refused = client.post("/api/tasks", json={"title": "Ghost", "description": "Hi.", "persona_id": "persona_none"})
    assert refused.status_code == 422
    assert all(task["title"] != "Ghost" for task in client.get("/api/tasks").json())


def test_a_channel_answers_as_its_persona_and_stops_without_it(
    channel_setup: tuple[Path, TestClient, str, str], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    ws, api, pairing_id, _project = channel_setup
    seen = _capture(monkeypatch)
    persona = api.post("/api/personas", json=READER).json()
    path = f"/api/channels/pairings/{pairing_id}/persona"
    assert api.put(path, json={"persona_id": "persona_none"}).json().get("ok") is not True
    saved = api.put(path, json={"persona_id": persona["persona_id"]})
    assert saved.status_code == 200, saved.text
    stale = api.put(path, json={"persona_id": None, "expected_revision": "old"})
    assert stale.status_code == 409 or stale.json().get("reason_code") == "channel_conflict"

    assert api.post(TELEGRAM, headers=HEADERS, json=_update(1)).json()["routed"] is True
    _narrowed(seen[0])

    with SQLiteStore(ws).connect() as connection:
        connection.execute("DELETE FROM personas")
    answer = api.post(TELEGRAM, headers=HEADERS, json=_update(2)).json()
    assert (answer["routed"], answer["reason_code"]) == (False, "channel_persona_missing")
    assert len(seen) == 1
