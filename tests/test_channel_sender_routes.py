"""06 §3 — message routing rules: exact sender bindings to a project and conversation."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.storage.sqlite import SQLiteStore
from tests.test_phase_4_channels import _enable, _telegram_pairing, _ws

TELEGRAM = "/api/channels/channel.telegram/telegram"
HEADERS = {"X-Telegram-Bot-Api-Secret-Token": "s3cret"}


def _update(update_id: int, sender: int = 4242, text: str = "status?") -> dict[str, object]:
    return {"update_id": update_id, "message": {"from": {"id": sender}, "chat": {"id": sender, "type": "private"}, "text": text}}


@pytest.fixture()
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, TestClient, str, str]:
    ws = _ws(tmp_path)
    _enable(ws, "external_channel_runtime")
    _telegram_pairing(ws, senders=["4242", "5151"])
    monkeypatch.setenv("RAIKER_CHANNEL_INBOUND_SECRET", "s3cret")
    store = SQLiteStore(ws)
    pairing = store.get_channel_pairing_by_connector("channel.telegram")
    assert pairing is not None
    pairing_id = str(pairing["pairing_id"])
    store.set_channel_pairing_routing(
        pairing_id, routing_mode="new_turn", target_session_id=None, owner_sender_id="4242", approval_relay_enabled=False
    )
    user_id = store.principal_user_id("principal_owner")
    store.create_project("proj_ops", "Ops", "ops", owner_user_id=user_id)
    client = TestClient(create_app(ws))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    client.headers.update({"Authorization": f"Bearer {token}"})
    return ws, client, pairing_id, "proj_ops"


def _bind(client: TestClient, pairing_id: str, routes: list[dict[str, object]]) -> object:
    return client.put(f"/api/channels/pairings/{pairing_id}/sender-routes", json={"routes": routes})


def test_a_bound_sender_lands_once_in_its_project_and_the_receipt_names_the_rule(
    setup: tuple[Path, TestClient, str, str],
) -> None:
    ws, client, pairing_id, project = setup
    saved = _bind(client, pairing_id, [{"sender_id": "4242", "project_id": project}])
    assert saved.status_code == 200, saved.text  # type: ignore[attr-defined]
    revision = saved.json()["revision"]  # type: ignore[attr-defined]

    preview = client.get(f"/api/channels/pairings/{pairing_id}/route-preview", params={"sender_id": "4242"}).json()
    assert (preview["rule"], preview["project_id"], preview["revision"]) == ("sender", project, revision)

    first = client.post(TELEGRAM, headers=HEADERS, json=_update(1))
    again = client.post(TELEGRAM, headers=HEADERS, json=_update(1))
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["routed"] is True
    assert body["route_rule"]["rule"] == "sender" and body["route_rule"]["revision"] == revision
    session = SQLiteStore(ws).load_session(body["session_id"])
    assert session is not None and session["project_id"] == project
    assert again.json()["reason_code"] == "duplicate_event"


def test_an_absent_binding_falls_back_to_the_pairing_route(setup: tuple[Path, TestClient, str, str]) -> None:
    _ws_, client, pairing_id, project = setup
    _bind(client, pairing_id, [{"sender_id": "5151", "project_id": project}])
    preview = client.get(f"/api/channels/pairings/{pairing_id}/route-preview", params={"sender_id": "4242"}).json()
    assert preview["rule"] == "pairing" and preview["project_id"] is None and preview["reason_code"] is None


def test_ambiguous_unknown_or_unverified_bindings_are_refused(setup: tuple[Path, TestClient, str, str]) -> None:
    _ws_, client, pairing_id, project = setup
    twice = _bind(client, pairing_id, [{"sender_id": "4242", "project_id": project}, {"sender_id": "4242", "project_id": project}])
    assert twice.status_code == 422 and "channel_route_ambiguous" in twice.text  # type: ignore[attr-defined]
    stranger = _bind(client, pairing_id, [{"sender_id": "9999", "project_id": project}])
    assert "channel_route_sender_not_allowlisted" in stranger.text  # type: ignore[attr-defined]
    missing = _bind(client, pairing_id, [{"sender_id": "4242", "project_id": "proj_none"}])
    assert "channel_route_project_unknown" in missing.text  # type: ignore[attr-defined]


def test_a_revoked_sender_binding_is_not_used(setup: tuple[Path, TestClient, str, str]) -> None:
    ws, client, pairing_id, project = setup
    assert _bind(client, pairing_id, [{"sender_id": "5151", "project_id": project}]).status_code == 200  # type: ignore[attr-defined]
    revoked = client.put(f"/api/channels/pairings/{pairing_id}/senders", json={"senders": ["4242"]})
    assert revoked.status_code == 200, revoked.text
    preview = client.get(f"/api/channels/pairings/{pairing_id}/route-preview", params={"sender_id": "5151"}).json()
    assert preview["rule"] == "pairing" and preview["reason_code"] == "channel_route_sender_revoked"
