"""Remote MCP servers: any request header, and sign-in in the browser (MCP authorization)."""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.fernet import Fernet

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.runtime import mcp_remote_auth as auth
from raiker.storage.sqlite import SQLiteStore

ENDPOINT = "https://mcp.example.com/mcp"
SERVER = {"server_id": "mcp_1", "transport": "http", "endpoint_url": ENDPOINT}


@pytest.fixture
def store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SQLiteStore:
    monkeypatch.setenv("RAIKER_CONNECTOR_VAULT_KEY", Fernet.generate_key().decode())
    # No DNS from a test: every URL here is the fake server's.
    monkeypatch.setattr(auth, "_checked", lambda url: url)
    auth.reset_attempts()
    bootstrap_owner("owner1", "Owner", workspace_root=tmp_path)
    return SQLiteStore(tmp_path)


class FakeOAuthServer:
    """A remote MCP server that is also its authorization server's resource."""

    def __init__(self) -> None:
        self.registered: list[dict[str, Any]] = []
        self.token_forms: list[dict[str, str]] = []
        self.issued = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path == "/mcp":
            return httpx.Response(
                401,
                headers={
                    "WWW-Authenticate": 'Bearer resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource/mcp"'
                },
            )
        if path == "/.well-known/oauth-protected-resource/mcp":
            return httpx.Response(
                200,
                json={
                    "resource": ENDPOINT,
                    "authorization_servers": ["https://auth.example.com"],
                    "scopes_supported": ["read", "write"],
                },
            )
        if path == "/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "issuer": "https://auth.example.com",
                    "authorization_endpoint": "https://auth.example.com/authorize",
                    "token_endpoint": "https://auth.example.com/token",
                    "registration_endpoint": "https://auth.example.com/register",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        if path == "/register":
            body = json.loads(request.content)
            self.registered.append(body)
            return httpx.Response(201, json={"client_id": "dyn-client"})
        if path == "/token":
            form = dict(urllib.parse.parse_qsl(request.content.decode()))
            self.token_forms.append(form)
            self.issued += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"at-{self.issued}",
                    "refresh_token": f"rt-{self.issued}",
                    "expires_in": 3600,
                },
            )
        return httpx.Response(404)


def _client(server: FakeOAuthServer) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(server))


def test_sign_in_discovers_registers_and_stores_the_token(store: SQLiteStore) -> None:
    fake = FakeOAuthServer()
    url = auth.start(store, "owner1", SERVER, "http://127.0.0.1:8765", http=_client(fake))
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert url.startswith("https://auth.example.com/authorize?")
    assert query["client_id"] == "dyn-client"
    assert query["code_challenge_method"] == "S256"
    assert query["resource"] == ENDPOINT
    assert query["scope"] == "read write"
    assert query["redirect_uri"] == "http://127.0.0.1:8765/api/mcp-oauth/callback"
    assert fake.registered[0]["client_name"] == "Raiker"

    assert auth.complete(store, query["state"], "the-code", http=_client(fake)) == "mcp_1"
    form = fake.token_forms[0]
    assert form["grant_type"] == "authorization_code"
    assert form["code_verifier"] and form["resource"] == ENDPOINT
    assert auth.signed_in(store, "owner1", "mcp_1")
    headers, error = auth.remote_headers(store, "owner1", "mcp_1", None)
    assert error is None and headers["Authorization"] == "Bearer at-1"

    # A state is single use.
    with pytest.raises(auth.RemoteAuthError):
        auth.complete(store, query["state"], "again", http=_client(fake))
    assert auth.sign_out(store, "owner1", "mcp_1")
    assert not auth.signed_in(store, "owner1", "mcp_1")


def test_an_expired_token_is_refreshed(store: SQLiteStore) -> None:
    fake = FakeOAuthServer()
    url = auth.start(store, "owner1", SERVER, "http://127.0.0.1:8765", http=_client(fake))
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    auth.complete(store, state, "code", http=_client(fake))
    vault = auth._vault(store)
    credential = auth._read(store, "owner1", auth.OAUTH_PREFIX + "mcp_1")
    vault.put("owner1", auth.OAUTH_PREFIX + "mcp_1", credential, "2000-01-01T00:00:00+00:00")
    assert auth.access_token(store, "owner1", "mcp_1", http=_client(fake)) == "at-2"
    assert fake.token_forms[-1]["grant_type"] == "refresh_token"
    assert fake.token_forms[-1]["refresh_token"] == "rt-1"


def test_a_declined_or_unknown_return_is_refused(store: SQLiteStore) -> None:
    fake = FakeOAuthServer()
    url = auth.start(store, "owner1", SERVER, "http://127.0.0.1:8765", http=_client(fake))
    state = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))["state"]
    with pytest.raises(auth.RemoteAuthError) as declined:
        auth.complete(store, state, None, "access_denied", http=_client(fake))
    assert declined.value.reason == "mcp_sign_in_declined"
    with pytest.raises(auth.RemoteAuthError):
        auth.complete(store, "made-up", "code", http=_client(fake))


def test_sign_in_needs_the_loopback_address() -> None:
    with pytest.raises(auth.RemoteAuthError):
        auth.redirect_uri("https://raiker.example.com")
    assert (
        auth.redirect_uri("http://localhost:9000") == "http://127.0.0.1:9000/api/mcp-oauth/callback"
    )


def test_headers_are_stored_without_showing_their_values(
    store: SQLiteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert auth.set_header(store, "owner1", "mcp_1", "X-Api-Key", "secret-literal") is None
    assert auth.set_header(store, "owner1", "mcp_1", "X-Team", "${TEAM_ID}") is None
    assert auth.set_header(store, "owner1", "mcp_1", "Host", "evil") == "mcp_header_reserved"
    view = auth.header_view(store, "owner1", "mcp_1")
    assert "secret-literal" not in json.dumps(view)
    assert {"name": "X-Team", "source": "environment", "variable": "TEAM_ID"} in view

    monkeypatch.delenv("TEAM_ID", raising=False)
    assert auth.remote_headers(store, "owner1", "mcp_1", None) == (
        {},
        "mcp_remote_header_variable_missing",
    )
    monkeypatch.setenv("TEAM_ID", "t-9")
    headers, error = auth.remote_headers(store, "owner1", "mcp_1", None)
    assert error is None
    assert headers == {"X-Api-Key": "secret-literal", "X-Team": "t-9"}
    assert auth.remove_header(store, "owner1", "mcp_1", "x-team")
    auth.forget_server(store, "owner1", "mcp_1")
    assert auth.header_view(store, "owner1", "mcp_1") == []


def test_googles_own_gmail_server_signs_in_with_the_saved_google_client(
    store: SQLiteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.runtime import connector_oauth

    gmail = {
        "server_id": "mcp_g",
        "transport": "http",
        "endpoint_url": "https://gmailmcp.googleapis.com/mcp/v1",
    }
    monkeypatch.setattr(
        auth,
        "discover",
        lambda _http, _url: {
            "metadata": {
                "authorization_endpoint": "https://accounts.google.com/o/oauth2/v2/auth",
                "token_endpoint": "https://oauth2.googleapis.com/token",
            },
            "scopes": ["https://mail.google.com/"],
        },
    )
    monkeypatch.setattr(connector_oauth, "client_for", lambda *_a: None)
    with pytest.raises(auth.RemoteAuthError) as missing:
        auth.start(store, "owner1", gmail, "http://127.0.0.1:8765")
    assert missing.value.reason == "mcp_sign_in_client_required:google"

    monkeypatch.setattr(
        connector_oauth,
        "client_for",
        lambda *_a: {"client_id": "g-id", "client_secret": "g-secret"},
    )
    url = auth.start(store, "owner1", gmail, "http://127.0.0.1:8765")
    query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    assert query["client_id"] == "g-id"
    # The least scope, not full mailbox access; and a refresh token.
    assert query["scope"].split() == [
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
    ]
    assert query["access_type"] == "offline" and query["prompt"] == "consent"
