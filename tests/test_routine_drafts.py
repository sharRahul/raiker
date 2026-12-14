"""06 §1 — Make this a routine: a switched-off draft, edited, then activated after checks."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.storage.sqlite import SQLiteStore

WEBHOOKS = "channel.webhooks"


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    (tmp_path / "config").mkdir(exist_ok=True)
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    return tmp_path


@pytest.fixture()
def model_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    """The routine's model passed its check (the doctor's own wording)."""
    from raiker.tasks import doctor

    monkeypatch.setattr(doctor, "_model", lambda *_a: doctor._check("model", "Its model", "ok", "ready"))


@pytest.fixture()
def client(workspace: Path, offline_default_model: None) -> TestClient:
    client = TestClient(create_app(workspace))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


def _later(hours: int = 2) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _task(client: TestClient, task_id: object) -> dict[str, object]:
    return next(task for task in client.get("/api/tasks").json() if task["task_id"] == task_id)


def _draft(client: TestClient, **extra: object) -> dict[str, object]:
    created = client.post(
        "/api/tasks",
        json={"title": "Weekly report", "description": "Summarise this week's closed issues.", "draft": True, **extra},
    )
    assert created.status_code == 201, created.text
    return created.json()


def test_a_draft_is_saved_switched_off_and_never_claimed(client: TestClient, workspace: Path) -> None:
    draft = _draft(client, scheduled_at="2020-01-01T00:00:00Z", recurrence="weekly")
    assert draft["status"] == "draft"
    store = SQLiteStore(workspace)
    assert store.claim_due_tasks("2099-01-01T00:00:00Z") == []
    # Run now is for live routines only.
    assert client.post(f"/api/tasks/{draft['task_id']}/run").status_code == 409


def test_edits_persist_and_activation_checks_the_schedule(client: TestClient, model_ready: None) -> None:
    task_id = _draft(client)["task_id"]
    refused = client.post(f"/api/tasks/{task_id}/activate")
    assert refused.status_code == 409
    assert "draft_blocked:schedule" in refused.text

    when = _later()
    edited = client.put(
        f"/api/tasks/{task_id}/draft",
        json={"title": "Friday report", "description": "Summarise closed issues.", "scheduled_at": when, "recurrence": "weekly"},
    )
    assert edited.status_code == 200, edited.text
    reopened = _task(client, task_id)
    assert (reopened["title"], reopened["objective"], reopened["status"]) == ("Friday report", "Summarise closed issues.", "draft")

    activated = client.post(f"/api/tasks/{task_id}/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["status"] == "queued"
    # A live routine is not rewritten through the draft route, nor activated twice.
    assert client.put(f"/api/tasks/{task_id}/draft", json={"title": "x"}).status_code == 409
    assert client.post(f"/api/tasks/{task_id}/activate").status_code == 409


def test_a_past_first_run_or_a_revoked_destination_blocks_activation(
    client: TestClient, workspace: Path, model_ready: None
) -> None:
    past = _draft(client, scheduled_at="2020-01-01T00:00:00Z")["task_id"]
    assert "draft_blocked:schedule" in client.post(f"/api/tasks/{past}/activate").text

    paired = client.post(
        "/api/channels/pairings", json={"connector_id": WEBHOOKS, "display_name": "Ops room", "senders": ["ops"]}
    )
    assert paired.status_code == 200, paired.text
    task_id = _draft(client, scheduled_at=_later(), deliver_to=WEBHOOKS, deliver_consent=True)["task_id"]
    store = SQLiteStore(workspace)
    pairing = store.get_channel_pairing_by_connector(WEBHOOKS)
    assert pairing is not None
    assert client.delete(f"/api/channels/pairings/{pairing['pairing_id']}").status_code in {200, 204}
    blocked = client.post(f"/api/tasks/{task_id}/activate")
    assert blocked.status_code == 409, blocked.text
    assert "draft_blocked:delivery" in blocked.text
    assert _task(client, task_id)["status"] == "draft"


def test_a_draft_refuses_a_secret_and_an_unknown_project(client: TestClient) -> None:
    secret = client.post(
        "/api/tasks",
        json={"title": "Report", "description": "Fetch it with api_key=ABCDEF1234567890abcdef.", "draft": True},
    )
    assert secret.status_code == 422 and "routine_draft_secret_like" in secret.text
    task_id = _draft(client)["task_id"]
    assert client.put(f"/api/tasks/{task_id}/draft", json={"project_id": "proj_missing"}).status_code == 422


def test_no_usable_model_blocks_activation_with_its_reason(client: TestClient) -> None:
    task_id = _draft(client, scheduled_at=_later())["task_id"]
    blocked = client.post(f"/api/tasks/{task_id}/activate")
    assert blocked.status_code == 409
    assert "draft_blocked:model" in blocked.text and "Choose one in Models" in blocked.text
    assert _task(client, task_id)["status"] == "draft"


def test_a_build_draft_keeps_builds_project_rule(client: TestClient) -> None:
    """Make this a routine from Build: the same owner and project checks as Chat, and Build's own."""
    no_project = client.post(
        "/api/tasks",
        json={"title": "Fix", "description": "Fix the flaky test.", "draft": True, "surface": "build"},
    )
    assert no_project.status_code == 422 and "build_task_requires_project" in no_project.text
    unknown = client.post(
        "/api/tasks",
        json={
            "title": "Fix", "description": "Fix the flaky test.", "draft": True,
            "surface": "build", "project_id": "proj_missing",
        },
    )
    assert unknown.status_code == 422 and "unknown_project" in unknown.text
    project = client.post("/api/projects", json={"name": "Site"})
    assert project.status_code in {200, 201}, project.text
    draft = _draft(client, surface="build", project_id=project.json()["project_id"])
    assert draft["status"] == "draft"
    assert draft["surface"] == "build"
