"""The connector store, driven by an imported manifest.

The shipped catalogue lists Outlook alone. Gmail, Calendar, Slack and the rest
connect as MCP servers, so the store's engine is now reached through
**Import manifest**: an OpenAPI document the owner brings for a catalogue
connector. These tests drive that path end to end on Outlook with a small
Microsoft Graph manifest: install, credential, enable, the activities the
manifest declares, presets, approvals, exactly-once execution, the host the
call may reach, and what is kept out of the audit trail.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.api.sessions import ApiSessionStore
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import utc_now
from raiker.runtime import connector_ecosystem
from raiker.runtime.connector_ecosystem import ConnectorCatalog, ConnectorInvoker, ConnectorVault
from raiker.storage.sqlite import SQLiteStore

OWNER = "principal_owner"
TOKEN = "graph-secret-token"


def graph_manifest(
    *, host: str = "graph.microsoft.com", send_path: str = "/v1.0/me/sendMail"
) -> dict[str, Any]:
    return {
        "openapi": "3.0.0",
        "info": {"title": "Outlook (imported)", "version": "1"},
        "servers": [{"url": f"https://{host}"}],
        "paths": {
            "/v1.0/me/messages/{id}": {
                "get": {"operationId": "getMessage", "summary": "Read one message"}
            },
            send_path: {"post": {"operationId": "sendMail", "summary": "Send a message"}},
            "/v1.0/me/events/{id}": {
                "delete": {"operationId": "deleteEvent", "summary": "Delete an event"}
            },
        },
    }


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    return ws


@pytest.fixture
def client(workspace: Path) -> TestClient:
    return TestClient(create_app(workspace))


@pytest.fixture(autouse=True)
def _vault_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAIKER_CONNECTOR_VAULT_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("RAIKER_CONNECTOR_EGRESS_ALLOWLIST", raising=False)


@pytest.fixture
def auth(client: TestClient) -> dict[str, str]:
    response = client.post("/api/auth/session", json={"as_principal": None})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['token']}"}


@pytest.fixture
def graph(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Stand in for Microsoft Graph and record every request that reaches it."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"id": "AAMk1", "subject": "Invoice"}, request=request)

    real = httpx.AsyncClient

    def fake_client(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(handler)
        return real(*args, **kwargs)

    monkeypatch.setattr(connector_ecosystem.httpx, "AsyncClient", fake_client)
    return seen


def connect(
    client: TestClient,
    auth: dict[str, str],
    *,
    preset: str | None = "custom",
    manifest: dict[str, Any] | None = None,
) -> None:
    assert client.post("/api/connector-store/outlook/install", headers=auth).status_code == 200
    if preset is not None:
        assert (
            client.put(
                "/api/connector-store/outlook/preset", json={"preset": preset}, headers=auth
            ).status_code
            == 200
        )
    assert (
        client.put(
            "/api/connector-store/outlook/credentials",
            headers=auth,
            json={"values": {"access_token": TOKEN}},
        ).status_code
        == 200
    )
    imported = client.post(
        "/api/connector-store/outlook/manifest",
        headers=auth,
        json={"manifest": manifest or graph_manifest()},
    )
    assert imported.status_code == 200, imported.text
    assert (
        client.put("/api/connector-store/outlook/enabled?enabled=true", headers=auth).status_code
        == 200
    )


def outlook_row(client: TestClient, auth: dict[str, str]) -> dict[str, Any]:
    listing = client.get("/api/connector-store", headers=auth).json()
    return next(item for item in listing["connectors"] if item["connector_id"] == "outlook")


def act(
    client: TestClient,
    auth: dict[str, str],
    operation_id: str,
    arguments: dict[str, Any] | None = None,
) -> httpx.Response:
    return client.post(
        "/api/connector-store/outlook/actions",
        headers=auth,
        json={"operation_id": operation_id, "arguments": arguments or {}},
    )


# ── The catalogue ──────────────────────────────────────────────────────────


def test_the_shipped_catalogue_lists_outlook_alone() -> None:
    catalogue = ConnectorCatalog().list()
    assert [item.connector_id for item in catalogue] == ["outlook"]
    assert catalogue[0].host == "graph.microsoft.com"


def test_a_connector_the_catalogue_does_not_list_cannot_be_installed(
    client: TestClient, auth: dict[str, str]
) -> None:
    for removed in ("gmail", "slack", "github", "google-calendar"):
        assert (
            client.post(f"/api/connector-store/{removed}/install", headers=auth).status_code == 404
        )


# ── Install, credential, enable, uninstall ─────────────────────────────────


def test_install_connect_enable_and_uninstall(client: TestClient, auth: dict[str, str]) -> None:
    before = outlook_row(client, auth)
    assert before["installed"] is False and before["enabled"] is False
    connect(client, auth)
    after = outlook_row(client, auth)
    assert after["installed"] is True and after["enabled"] is True
    assert after["auth_status"] == "connected"
    assert TOKEN not in json.dumps(after)
    assert client.delete("/api/connector-store/outlook", headers=auth).status_code == 200
    assert outlook_row(client, auth)["installed"] is False


def test_the_credential_is_encrypted_at_rest(
    client: TestClient, auth: dict[str, str], workspace: Path
) -> None:
    connect(client, auth)
    store = SQLiteStore(workspace)
    database = b"".join(path.read_bytes() for path in workspace.rglob("*.db*") if path.is_file())
    assert TOKEN.encode() not in database
    assert ConnectorVault(store).get(OWNER, "outlook") == {"access_token": TOKEN}


# ── The manifest ───────────────────────────────────────────────────────────


def test_the_imported_manifest_supplies_the_activities(
    client: TestClient, auth: dict[str, str]
) -> None:
    connect(client, auth)
    operations = {op["operation_id"]: op for op in outlook_row(client, auth)["operations"]}
    assert set(operations) == {"getMessage", "sendMail", "deleteEvent"}
    assert operations["getMessage"]["method"] == "GET"
    assert operations["sendMail"]["method"] == "POST"


def test_a_manifest_that_is_not_openapi_is_refused(
    client: TestClient, auth: dict[str, str]
) -> None:
    assert client.post("/api/connector-store/outlook/install", headers=auth).status_code == 200
    refused = client.post(
        "/api/connector-store/outlook/manifest", headers=auth, json={"manifest": {"paths": "nope"}}
    )
    assert refused.status_code == 400
    assert refused.json()["detail"]["reason_code"]


def test_a_manifest_pointing_at_another_host_reaches_nothing(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth, manifest=graph_manifest(host="evil.test"))
    response = act(client, auth, "getMessage", {"path": {"id": "AAMk1"}})
    assert response.status_code >= 400
    assert "connector_manifest_host_denied" in response.text
    assert graph == []


# ── Reads ──────────────────────────────────────────────────────────────────


def test_a_read_runs_at_once_against_the_catalogue_host(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth)
    response = act(client, auth, "getMessage", {"path": {"id": "AAMk/1"}})
    assert response.status_code == 200, response.text
    assert len(graph) == 1
    sent = graph[0]
    assert sent.method == "GET"
    # A path argument cannot add a segment to the URL.
    assert str(sent.url) == "https://graph.microsoft.com/v1.0/me/messages/AAMk%2F1"
    assert sent.headers["Authorization"] == f"Bearer {TOKEN}"


def test_a_read_needs_the_connection_enabled(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth)
    assert (
        client.put("/api/connector-store/outlook/enabled?enabled=false", headers=auth).status_code
        == 200
    )
    refused = act(client, auth, "getMessage", {"path": {"id": "AAMk1"}})
    assert (refused.status_code, refused.json()["detail"]["reason_code"]) == (
        409,
        "connector_not_enabled",
    )
    assert graph == []


def test_an_operation_the_manifest_does_not_declare_is_refused(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth)
    assert act(client, auth, "deleteEverything").status_code == 400
    assert graph == []


# ── Presets ────────────────────────────────────────────────────────────────


def test_a_new_connection_starts_read_only(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset=None)
    assert outlook_row(client, auth)["preset"] == "read_only"
    refused = act(client, auth, "sendMail", {"body": {"message": {}}})
    assert (refused.status_code, refused.json()["detail"]["reason_code"]) == (
        409,
        "connection_read_only",
    )
    assert act(client, auth, "getMessage", {"path": {"id": "AAMk1"}}).status_code == 200
    assert [request.method for request in graph] == ["GET"]


def test_only_the_named_presets_are_accepted(client: TestClient, auth: dict[str, str]) -> None:
    connect(client, auth)
    for preset in ("ask", "custom", "read_only"):
        assert (
            client.put(
                "/api/connector-store/outlook/preset", json={"preset": preset}, headers=auth
            ).status_code
            == 200
        )
        assert outlook_row(client, auth)["preset"] == preset
    assert (
        client.put(
            "/api/connector-store/outlook/preset", json={"preset": "everything"}, headers=auth
        ).status_code
        == 422
    )


# ── Writes: approval and exactly-once ──────────────────────────────────────


def test_ask_before_changes_holds_a_send_until_it_is_approved_once(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset="ask")
    proposed = act(client, auth, "sendMail", {"body": {"message": {"subject": "Hello"}}})
    assert proposed.status_code == 200, proposed.text
    assert proposed.json()["status"] == "approval_required"
    assert proposed.json()["executes_action"] is False
    assert graph == []

    approval_id = proposed.json()["approval_id"]
    approved = client.post(
        f"/api/approvals/{approval_id}/resolve",
        headers=auth,
        json={"approve": True, "reason": "ok"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["executes_action"] is True
    assert [(r.method, r.url.path) for r in graph] == [("POST", "/v1.0/me/sendMail")]
    assert json.loads(graph[0].content) == {"message": {"subject": "Hello"}}

    again = client.post(
        f"/api/approvals/{approval_id}/resolve",
        headers=auth,
        json={"approve": True, "reason": "again"},
    )
    assert again.status_code == 409
    assert len(graph) == 1


def test_a_rejected_send_sends_nothing(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset="ask")
    approval_id = act(client, auth, "sendMail", {"body": {}}).json()["approval_id"]
    rejected = client.post(
        f"/api/approvals/{approval_id}/resolve",
        headers=auth,
        json={"approve": False, "reason": "no"},
    )
    assert rejected.status_code == 200
    assert graph == []


def test_a_pending_write_is_in_its_owners_inbox_and_no_one_elses(
    client: TestClient, auth: dict[str, str], workspace: Path
) -> None:
    connect(client, auth, preset="ask")
    approval_id = act(client, auth, "deleteEvent", {"path": {"id": "e1"}}).json()["approval_id"]
    inbox = client.get("/api/approvals?status_filter=pending", headers=auth).json()
    assert [item["approval_id"] for item in inbox] == [approval_id]

    with SQLiteStore(workspace).connect() as connection:
        connection.execute(
            """INSERT INTO principals
               (principal_id, principal_type, display_name, role_ids, domain_scopes,
                max_runtime_mode, created_at, is_active)
               VALUES ('principal_other', 'human', 'Other', '[]', '[]', 'development_preview', ?, 1)""",
            (utc_now(),),
        )
    token, _ = ApiSessionStore(workspace).create_session("principal_other")
    other = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/approvals?status_filter=pending", headers=other).json() == []
    assert client.get(f"/api/approvals/{approval_id}", headers=other).status_code == 404


def test_an_approval_runs_only_the_operation_it_reviewed(
    client: TestClient, auth: dict[str, str], workspace: Path, graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset="ask")
    store = SQLiteStore(workspace)
    reviewed = ConnectorInvoker(store).digest("outlook", "sendMail")
    # The manifest changes while the approval would wait: same id, new path.
    changed = graph_manifest(send_path="/v1.0/users/someone-else/sendMail")
    assert (
        client.post(
            "/api/connector-store/outlook/manifest", headers=auth, json={"manifest": changed}
        ).status_code
        == 200
    )
    with pytest.raises(ValueError, match="connector_operation_changed"):
        asyncio.run(
            ConnectorInvoker(store).invoke(
                OWNER, "outlook", "sendMail", {}, expected_digest=reviewed
            )
        )
    assert graph == []


def test_read_only_holds_even_for_a_write_approved_earlier(
    client: TestClient, auth: dict[str, str], workspace: Path, graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset="ask")
    approval_id = act(client, auth, "sendMail", {"body": {}}).json()["approval_id"]
    assert (
        client.put(
            "/api/connector-store/outlook/preset", json={"preset": "read_only"}, headers=auth
        ).status_code
        == 200
    )
    resolved = client.post(
        f"/api/approvals/{approval_id}/resolve",
        headers=auth,
        json={"approve": True, "reason": "ok"},
    )
    assert (resolved.status_code, resolved.json()["detail"]["reason_code"]) == (
        409,
        "connection_read_only",
    )
    assert graph == []


# ── Accounts ───────────────────────────────────────────────────────────────


def test_a_second_account_has_its_own_credential(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth)
    added = client.post(
        "/api/connector-store/outlook/accounts", json={"label": "Personal"}, headers=auth
    )
    assert added.status_code == 201, added.text
    account_id = added.json()["account_id"]
    assert (
        client.put(
            f"/api/connector-store/outlook/accounts/{account_id}/credentials",
            json={"values": {"access_token": "second-token"}},
            headers=auth,
        ).status_code
        == 200
    )
    response = client.post(
        "/api/connector-store/outlook/actions",
        headers=auth,
        json={
            "operation_id": "getMessage",
            "arguments": {"path": {"id": "m"}},
            "account_id": account_id,
        },
    )
    assert response.status_code == 200, response.text
    assert graph[-1].headers["Authorization"] == "Bearer second-token"
    refused = client.post(
        "/api/connector-store/outlook/actions",
        headers=auth,
        json={
            "operation_id": "getMessage",
            "arguments": {"path": {"id": "m"}},
            "account_id": "acct_not_mine",
        },
    )
    assert refused.status_code >= 400
    assert len(graph) == 1


# ── What is kept ───────────────────────────────────────────────────────────


def test_the_activity_log_names_the_write_and_keeps_nothing_it_carried(
    client: TestClient, auth: dict[str, str], graph: list[httpx.Request]
) -> None:
    connect(client, auth, preset="ask")
    approval_id = act(
        client, auth, "sendMail", {"body": {"message": {"subject": "Private subject"}}}
    ).json()["approval_id"]
    assert (
        client.post(
            f"/api/approvals/{approval_id}/resolve",
            headers=auth,
            json={"approve": True, "reason": "ok"},
        ).status_code
        == 200
    )
    activity = client.get("/api/connector-store/outlook/activity", headers=auth)
    assert activity.status_code == 200
    items = activity.json()["items"]
    assert [(item["operation_id"], item["status"]) for item in items] == [("sendMail", "completed")]
    text = json.dumps(activity.json())
    assert TOKEN not in text
    assert "Private subject" not in text and "Invoice" not in text
