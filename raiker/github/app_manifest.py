"""Registering the owner's own GitHub App with GitHub's App Manifest flow.

GitHub documents this as the way to register a preconfigured App for someone
("Registering a GitHub App from a manifest"):

1. Raiker sends the browser, by a form ``POST``, to
   ``https://github.com/settings/apps/new`` (or an organisation's
   ``…/organizations/ORG/settings/apps/new``) with the manifest and a ``state``.
2. The owner names the App and clicks **Create GitHub App**. GitHub sends the
   browser back to the manifest's ``redirect_url`` with a temporary ``code``
   and the same ``state``.
3. Raiker exchanges the code at ``POST /app-manifests/{code}/conversions`` and
   receives the App's id, slug, Client ID, client secret and private key.

All three steps must finish within an hour. The returned secrets go straight
into the vault, by reference, exactly as a hand-configured App's do; nothing
is pasted, nothing is shown. The App asks for what Raiker's GitHub features
use and no more (GITHUB_CONNECTION_SPEC §8): Contents write to push an
authorised branch, Pull requests write to open or update one, Issues read for
issue-to-PR, Metadata read. Webhooks stay off and the App is private.

Because the flow returns a client secret, the App can sign the owner in with
GitHub's web flow (state, PKCE S256 and the secret at the token endpoint) at
once. The device flow additionally needs **Enable Device Flow** switched on in
the App's settings, which a manifest cannot set.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import time
import urllib.parse
from typing import TYPE_CHECKING, Any

from raiker.github.apps import APP_VAULT_PRINCIPAL, store_secret_in_vault
from raiker.github.hosts import GITHUB_API_BASE, GITHUB_WEB_BASE
from raiker.github.http import GitHubHttp, GitHubHttpError

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore

#: GitHub's limit on the whole flow: register, return and exchange.
MANIFEST_ATTEMPT_SECONDS = 3600

#: What Raiker's GitHub features need, and no more.
APP_PERMISSIONS: dict[str, str] = {
    "contents": "write",
    "pull_requests": "write",
    "issues": "read",
    "metadata": "read",
}

HOMEPAGE = "https://github.com/sharRahul/Raiker"
CALLBACK_PATH = "/api/github/callback"
REDIRECT_PATH = "/api/github/app/manifest/callback"

_ORG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_CODE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")


class ManifestError(Exception):
    def __init__(self, reason: str, message: str = "") -> None:
        super().__init__(message or reason)
        self.reason = reason
        self.message = message or reason


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _attempt_key(state: str) -> str:
    return f"github_manifest:{_hash(state)}"


def _vault(store: SQLiteStore) -> Any:
    from raiker.runtime.connector_ecosystem import ConnectorVault

    return ConnectorVault(store)


def _origin(base_url: str) -> str:
    """The origin GitHub sends the browser back to: this computer, or https."""
    parts = urllib.parse.urlsplit(base_url)
    host = (parts.hostname or "").lower()
    loopback = parts.scheme == "http" and host in {"127.0.0.1", "localhost"}
    if not (loopback or parts.scheme == "https") or not host:
        raise ManifestError(
            "github_app_manifest_needs_loopback_or_https",
            "Open Raiker on this computer (127.0.0.1) or over https to register a GitHub App.",
        )
    return f"{parts.scheme}://{parts.netloc}"


def build_manifest(origin: str, name: str | None = None) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "url": HOMEPAGE,
        "description": "My own Raiker: reads issues, pushes branches and opens pull requests I approve.",
        "redirect_url": f"{origin}{REDIRECT_PATH}",
        "callback_urls": [f"{origin}{CALLBACK_PATH}"],
        "public": False,
        "request_oauth_on_install": False,
        "default_permissions": dict(APP_PERMISSIONS),
        "default_events": [],
    }
    if name:
        manifest["name"] = name[:34]
    return manifest


def start(
    store: SQLiteStore,
    principal_id: str,
    session_ref: str,
    base_url: str,
    *,
    organization: str | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Where to post, the manifest to post, and the state that binds the answer.

    The attempt is the owner's and the Raiker session's that started it; it is
    kept hashed in the vault and lapses with GitHub's one-hour limit.
    """
    origin = _origin(base_url)
    if organization is not None and not _ORG.match(organization):
        raise ManifestError(
            "github_app_manifest_organization_invalid", "That is not a GitHub organisation name."
        )
    state = secrets.token_urlsafe(32)
    _vault(store).put(
        APP_VAULT_PRINCIPAL,
        _attempt_key(state),
        {
            "principal_id": principal_id,
            "session_ref": session_ref,
            "origin": origin,
            "expires": str(time.time() + MANIFEST_ATTEMPT_SECONDS),
        },
    )
    target = (
        f"{GITHUB_WEB_BASE}/organizations/{organization}/settings/apps/new"
        if organization
        else f"{GITHUB_WEB_BASE}/settings/apps/new"
    )
    manifest = build_manifest(origin, name)
    return {
        "action_url": f"{target}?{urllib.parse.urlencode({'state': state})}",
        "manifest": json.dumps(manifest, separators=(",", ":")),
        "expires_in": MANIFEST_ATTEMPT_SECONDS,
    }


def complete(
    store: SQLiteStore,
    principal_id: str,
    session_ref: str,
    *,
    state: str,
    code: str | None,
    updated_by: str | None = None,
    http: GitHubHttp | None = None,
) -> dict[str, Any]:
    """Exchange GitHub's code for the new App and keep it as the owner's own App."""
    vault = _vault(store)
    key = _attempt_key(state or "")
    attempt = vault.get(APP_VAULT_PRINCIPAL, key) if state else None
    if not attempt or attempt.get("principal_id") != principal_id:
        raise ManifestError(
            "github_app_manifest_state_invalid", "This link is not a registration Raiker started."
        )
    if attempt.get("session_ref") != session_ref:
        raise ManifestError(
            "github_app_manifest_other_session", "This registration was started elsewhere."
        )
    # Spent on first use, whatever happens next.
    with store.connect() as connection:
        connection.execute(
            "DELETE FROM connector_credentials WHERE principal_id=? AND connector_id=?",
            (APP_VAULT_PRINCIPAL, key),
        )
    if time.time() > float(attempt.get("expires") or 0):
        raise ManifestError(
            "github_app_manifest_expired", "That took longer than GitHub allows. Start again."
        )
    if not code or not _CODE.match(code):
        raise ManifestError("github_app_manifest_code_missing", "GitHub returned no code.")
    client = http or GitHubHttp()
    try:
        response = client.post_json(f"{GITHUB_API_BASE}/app-manifests/{code}/conversions")
    except GitHubHttpError as exc:
        raise ManifestError(exc.reason, "Couldn't reach GitHub.") from None
    data = response.data if isinstance(response.data, dict) else {}
    if response.status != 201 or not data.get("client_id") or not data.get("id"):
        raise ManifestError(
            f"github_app_manifest_conversion_failed:{response.status}",
            "GitHub did not hand over the new App. Start again.",
        )
    refs: dict[str, str] = {}
    for field, ref_name in (("client_secret", "client_secret_ref"), ("pem", "private_key_ref")):
        value = str(data.get(field) or "")
        if value:
            refs[ref_name] = json.dumps(store_secret_in_vault(store, f"byo_{field}", value))
    slug = str(data.get("slug") or "") or None
    store.upsert_github_app(
        "byo",
        updated_by=updated_by or principal_id,
        app_id=str(data["id"]),
        client_id=str(data["client_id"]),
        slug=slug,
        callback_url=f"{attempt['origin']}{CALLBACK_PATH}",
        webhooks_enabled=0,
        **refs,
    )
    return {
        "app_id": str(data["id"]),
        "client_id": str(data["client_id"]),
        "slug": slug,
        "install_url": f"{GITHUB_WEB_BASE}/apps/{slug}/installations/new" if slug else None,
        "settings_url": f"{GITHUB_WEB_BASE}/settings/apps/{slug}" if slug else None,
    }
