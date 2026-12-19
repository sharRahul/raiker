"""Registering the owner's GitHub App through GitHub's App Manifest flow.

GitHub's documented flow: post a manifest to ``github.com/settings/apps/new``
with a ``state``, receive a temporary ``code`` back at the manifest's
``redirect_url``, and exchange it at ``POST /app-manifests/{code}/conversions``
within an hour. These tests pin what makes that safe and what it must produce:
least permissions, no webhook, a private App, an answer bound to the owner's
own attempt and session, secrets that go only to the vault, and an App that
can sign the owner in with GitHub's web flow straight away.
"""

from __future__ import annotations

import contextlib
import json
import urllib.parse
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.api.sessions import ApiSessionStore
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.github import app_manifest
from raiker.github.apps import identity, read_secret
from raiker.github.auth import GitHubSignIn
from raiker.github.http import GitHubHttp
from raiker.storage.sqlite import SQLiteStore
from tests.github_fakes import FakeGitHub

OWNER = "principal_owner"
SESSION = "sess_owner"
BASE = "http://127.0.0.1:8765/"
NEW_APP = {
    "id": 31337,
    "slug": "raiker-octo",
    "client_id": "Iv23liManifestClient",
    "client_secret": "manifest-client-secret-value",
    # Assembled, so no key-shaped literal sits in the repository's own scan.
    "pem": "-----BEGIN " + "RSA PRIVATE KEY-----\nmanifest-key\n-----END " + "RSA PRIVATE KEY-----\n",
    "webhook_secret": None,
    "html_url": "https://github.com/apps/raiker-octo",
}


@pytest.fixture(autouse=True)
def _vault_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RAIKER_CONNECTOR_VAULT_KEY", Fernet.generate_key().decode())


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    return ws


@pytest.fixture
def store(workspace: Path) -> SQLiteStore:
    return SQLiteStore(workspace)


@pytest.fixture
def github() -> FakeGitHub:
    return FakeGitHub()


@contextlib.contextmanager
def refused(reason: str) -> Iterator[None]:
    """A refusal is named by its reason code, not by the words shown to the owner."""
    with pytest.raises(app_manifest.ManifestError) as raised:
        yield
    assert reason in raised.value.reason, raised.value.reason


def _paths(github: FakeGitHub) -> list[str]:
    return [urllib.parse.urlsplit(str(r["url"])).path for r in github.requests]


def _state(started: dict[str, Any]) -> str:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(started["action_url"]).query))["state"]


def _exchange(
    store: SQLiteStore, github: FakeGitHub, state: str, code: str = "code-1", **kw: Any
) -> dict[str, Any]:
    github.manifest_codes.setdefault("code-1", dict(NEW_APP))
    return app_manifest.complete(
        store,
        kw.pop("principal_id", OWNER),
        kw.pop("session_ref", SESSION),
        state=state,
        code=code,
        http=GitHubHttp(github),
    )


# ── Step 1: the manifest Raiker posts ──────────────────────────────────────


class TestTheManifest:
    def test_it_posts_to_githubs_new_app_page_with_a_state(self, store: SQLiteStore) -> None:
        started = app_manifest.start(store, OWNER, SESSION, BASE)
        url = urllib.parse.urlsplit(started["action_url"])
        assert (url.scheme, url.netloc, url.path) == ("https", "github.com", "/settings/apps/new")
        assert len(_state(started)) >= 40
        assert started["expires_in"] == 3600

    def test_an_organisation_gets_its_own_page(self, store: SQLiteStore) -> None:
        started = app_manifest.start(store, OWNER, SESSION, BASE, organization="acme-co")
        assert (
            urllib.parse.urlsplit(started["action_url"]).path
            == "/organizations/acme-co/settings/apps/new"
        )
        with refused("organization_invalid"):
            app_manifest.start(store, OWNER, SESSION, BASE, organization="../evil")

    def test_it_asks_for_least_permissions_no_webhook_and_a_private_app(
        self, store: SQLiteStore
    ) -> None:
        manifest = json.loads(app_manifest.start(store, OWNER, SESSION, BASE)["manifest"])
        assert manifest["default_permissions"] == {
            "contents": "write",
            "pull_requests": "write",
            "issues": "read",
            "metadata": "read",
        }
        assert manifest["public"] is False
        assert manifest["default_events"] == []
        assert "hook_attributes" not in manifest
        assert manifest["request_oauth_on_install"] is False

    def test_github_returns_to_this_computer(self, store: SQLiteStore) -> None:
        manifest = json.loads(app_manifest.start(store, OWNER, SESSION, BASE)["manifest"])
        assert manifest["redirect_url"] == "http://127.0.0.1:8765/api/github/app/manifest/callback"
        assert manifest["callback_urls"] == ["http://127.0.0.1:8765/api/github/callback"]

    def test_a_plain_http_host_that_is_not_this_computer_is_refused(
        self, store: SQLiteStore
    ) -> None:
        for base in ("http://192.168.1.4:8765/", "http://evil.test/"):
            with refused("needs_loopback_or_https"):
                app_manifest.start(store, OWNER, SESSION, base)
        assert app_manifest.start(store, OWNER, SESSION, "https://raiker.example.org/")[
            "action_url"
        ]


# ── Steps 2 and 3: the answer and the exchange ─────────────────────────────


class TestTheExchange:
    def test_the_code_becomes_the_owners_app_with_secrets_only_in_the_vault(
        self, store: SQLiteStore, github: FakeGitHub, workspace: Path
    ) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        made = _exchange(store, github, state)
        assert made["install_url"] == "https://github.com/apps/raiker-octo/installations/new"
        assert "/app-manifests/code-1/conversions" in _paths(github)

        app = identity(store, "byo")
        assert app is not None
        assert (app.client_id, app.app_id, app.slug) == (
            "Iv23liManifestClient",
            "31337",
            "raiker-octo",
        )
        assert app.has_client_secret and app.has_private_key
        assert app.callback_url == "http://127.0.0.1:8765/api/github/callback"
        assert app.webhooks_enabled is False

        row = store.load_github_app("byo") or {}
        assert read_secret(store, row["client_secret_ref"]) == NEW_APP["client_secret"]
        assert "BEGIN RSA PRIVATE KEY" in read_secret(store, row["private_key_ref"])
        # The settings row holds where the secrets are, never what they are.
        assert NEW_APP["client_secret"] not in json.dumps(row)
        database = b"".join(p.read_bytes() for p in workspace.rglob("*.db*") if p.is_file())
        assert NEW_APP["client_secret"].encode() not in database
        assert b"manifest-key" not in database

    def test_the_saved_app_signs_in_with_githubs_web_flow_at_once(
        self, store: SQLiteStore, github: FakeGitHub
    ) -> None:
        _exchange(store, github, _state(app_manifest.start(store, OWNER, SESSION, BASE)))
        _attempt, url = GitHubSignIn(store, OWNER, http=GitHubHttp(github)).start_browser(
            SESSION, app_ref="byo"
        )
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        assert url.startswith("https://github.com/login/oauth/authorize?")
        assert query["client_id"] == "Iv23liManifestClient"
        assert query["redirect_uri"] == "http://127.0.0.1:8765/api/github/callback"
        assert query["code_challenge_method"] == "S256" and query["state"]

    def test_a_state_is_used_once(self, store: SQLiteStore, github: FakeGitHub) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        _exchange(store, github, state)
        github.manifest_codes["code-2"] = dict(NEW_APP)
        with refused("state_invalid"):
            _exchange(store, github, state, code="code-2")

    def test_a_forged_state_saves_nothing_and_asks_github_nothing(
        self, store: SQLiteStore, github: FakeGitHub
    ) -> None:
        app_manifest.start(store, OWNER, SESSION, BASE)
        with refused("state_invalid"):
            _exchange(store, github, "forged")
        assert store.load_github_app("byo") is None
        assert not any("app-manifests" in path for path in _paths(github))

    def test_only_the_session_and_owner_that_started_it_can_finish(
        self, store: SQLiteStore, github: FakeGitHub
    ) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        with refused("other_session"):
            _exchange(store, github, state, session_ref="sess_other")
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        with refused("state_invalid"):
            _exchange(store, github, state, principal_id="principal_other")
        assert store.load_github_app("byo") is None

    def test_an_attempt_lapses_after_githubs_hour(
        self, store: SQLiteStore, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        real = app_manifest.time.time
        monkeypatch.setattr(app_manifest.time, "time", lambda: real() + 3601)
        with refused("expired"):
            _exchange(store, github, state)
        assert store.load_github_app("byo") is None

    def test_a_code_github_will_not_convert_saves_nothing(
        self, store: SQLiteStore, github: FakeGitHub
    ) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        with refused("conversion_failed:404"):
            app_manifest.complete(
                store, OWNER, SESSION, state=state, code="unknown", http=GitHubHttp(github)
            )
        assert store.load_github_app("byo") is None

    def test_a_malformed_code_never_reaches_github(
        self, store: SQLiteStore, github: FakeGitHub
    ) -> None:
        state = _state(app_manifest.start(store, OWNER, SESSION, BASE))
        with refused("code_missing"):
            app_manifest.complete(
                store, OWNER, SESSION, state=state, code="../../user", http=GitHubHttp(github)
            )
        assert not any("app-manifests" in path for path in _paths(github))


# ── The routes ─────────────────────────────────────────────────────────────


class TestTheRoutes:
    def _client(
        self, workspace: Path, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> tuple[TestClient, dict[str, str]]:
        from raiker.api import routes_github

        monkeypatch.setattr(routes_github, "_http", lambda: GitHubHttp(github))
        monkeypatch.setattr(app_manifest, "_origin", lambda _base: "http://127.0.0.1:8765")
        token, _ = ApiSessionStore(workspace).create_session(OWNER)
        return TestClient(create_app(workspace)), {"Authorization": f"Bearer {token}"}

    def test_start_needs_a_signed_in_owner(
        self, workspace: Path, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, h = self._client(workspace, github, monkeypatch)
        assert client.post("/api/github/app/manifest", json={}).status_code == 401
        started = client.post("/api/github/app/manifest", json={}, headers=h)
        assert started.status_code == 200, started.text
        assert json.loads(started.json()["manifest"])["public"] is False

    def test_the_callback_saves_the_app_and_points_to_installing_it(
        self, workspace: Path, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, h = self._client(workspace, github, monkeypatch)
        started = client.post("/api/github/app/manifest", json={}, headers=h).json()
        github.manifest_codes["code-1"] = dict(NEW_APP)
        page = client.get(
            "/api/github/app/manifest/callback",
            params={"state": _state(started), "code": "code-1"},
            headers=h,
        )
        assert page.status_code == 200
        assert "https://github.com/apps/raiker-octo/installations/new" in page.text
        assert str(NEW_APP["client_secret"]) not in page.text
        connection = client.get("/api/github", headers=h).json()
        assert any(app["client_id"] == "Iv23liManifestClient" for app in connection["apps"])

    def test_a_forged_callback_says_so_and_saves_nothing(
        self, workspace: Path, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, h = self._client(workspace, github, monkeypatch)
        page = client.get(
            "/api/github/app/manifest/callback", params={"state": "forged", "code": "c"}, headers=h
        )
        assert page.status_code == 400 and "not a registration Raiker started" in page.text
        assert SQLiteStore(workspace).load_github_app("byo") is None


def test_the_redactor_keeps_only_a_sign_in_urls_public_parameters() -> None:
    from raiker.api.redaction import redact_response_body

    url = (
        "https://github.com/settings/apps/new?state="
        + "s" * 10
        + "Qx7_kP2mZ9vL4nR8tY1wE6uI3oA5sD0fG&token=ghp_"
        + "a" * 36
    )
    kept = redact_response_body({"action_url": url})["action_url"]
    assert "Qx7_kP2mZ9vL4nR8tY1wE6uI3oA5sD0fG" in kept
    assert "ghp_" not in kept
