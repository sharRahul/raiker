from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import raiker.app.tray as tray_module
from raiker.api.app import create_app
from raiker.api.routes_tray import arm_tray_bootstrap
from raiker.api.sessions import ApiSessionStore
from raiker.app.tray import _exchange
from raiker.cli.principal_resolver import bootstrap_owner


def test_tray_bootstrap_is_one_time_and_host_control_scoped(tmp_path: Path) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    app = create_app(tmp_path, tray_bootstrap_secret="one-time-secret")
    client = TestClient(app)

    exchanged = client.post("/api/tray/session", json={"secret": "one-time-secret"})
    assert exchanged.status_code == 200
    headers = {"Authorization": f"Bearer {exchanged.json()['token']}"}
    assert client.get("/api/host", headers=headers).status_code == 200
    assert client.get("/api/tasks", headers=headers).status_code == 403
    assert client.post("/api/tray/session", json={"secret": "one-time-secret"}).status_code == 401


def test_tray_bootstrap_rejects_wrong_secret(tmp_path: Path) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    client = TestClient(create_app(tmp_path, tray_bootstrap_secret="right"))
    assert client.post("/api/tray/session", json={"secret": "wrong"}).status_code == 401


def test_tray_waits_for_first_run_owner_instead_of_giving_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = 0

    def post(*args: object, **kwargs: object) -> SimpleNamespace:
        nonlocal attempts
        attempts += 1
        if attempts <= 20:
            return SimpleNamespace(is_success=False, status_code=409)
        return SimpleNamespace(is_success=True, json=lambda: {"token": "host-token"})

    monkeypatch.setattr(tray_module.httpx, "post", post)
    monkeypatch.setattr(tray_module.threading.Event, "wait", lambda self, timeout: True)

    assert _exchange("http://127.0.0.1:8765", "secret") == "host-token"
    assert attempts == 21


def test_tray_stops_on_a_consumed_secret_instead_of_polling_forever(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # BUG-362 — a 401 can never turn into a session; the tray must not retry it.
    attempts = 0

    def post(*args: object, **kwargs: object) -> SimpleNamespace:
        nonlocal attempts
        attempts += 1
        assert isinstance(kwargs["timeout"], (int, float)) and kwargs["timeout"] >= 10
        return SimpleNamespace(is_success=False, status_code=401 if attempts > 2 else 409)

    monkeypatch.setattr(tray_module.httpx, "post", post)
    monkeypatch.setattr(tray_module.threading.Event, "wait", lambda self, timeout: True)

    assert _exchange("http://127.0.0.1:8765", "secret") is None
    assert attempts == 3


def test_the_tray_signs_in_again_only_after_its_session_expired(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    app = create_app(tmp_path)
    client = TestClient(app)
    monkeypatch.setattr(tray_module.httpx, "post", lambda url, json, timeout: client.post(url, json=json))
    monkeypatch.setattr(
        tray_module.httpx, "request",
        lambda method, url, json, timeout, headers: client.request(method, url, json=json, headers=headers),
    )
    armed: list[str] = []

    def new_secret() -> str:
        armed.append(arm_tray_bootstrap(app))
        return armed[-1]

    session = tray_module._TraySession("http://testserver", new_secret)
    first = session.request("GET", "/api/host")
    assert first is not None and first.status_code == 200

    # Expired: signed in again.
    session._ends = 0.0
    renewed = session.request("GET", "/api/host")
    assert renewed is not None and renewed.status_code == 200 and len(armed) == 2

    # Signed out by the owner: refused, and not undone once the hour has passed.
    whoami = ApiSessionStore(tmp_path).get_by_token(str(session._token))
    assert whoami is not None
    ApiSessionStore(tmp_path).revoke_session(whoami.session_id)
    refused = session.request("GET", "/api/host")
    assert refused is not None and refused.status_code == 401 and len(armed) == 2

    session._ends = 0.0
    assert session.request("GET", "/api/host") is None
    assert client.post("/api/tray/session", json={"secret": arm_tray_bootstrap(app)}).status_code == 401
