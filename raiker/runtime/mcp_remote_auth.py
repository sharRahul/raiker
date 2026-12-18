"""How Raiker authenticates to a remote MCP server: headers and browser sign-in.

The way Claude does it:

* **Headers.** A remote server may be given any request headers, such as an
  ``Authorization: Bearer ...`` or an ``X-Api-Key``. A value written as
  ``${VARIABLE}`` is read from the environment each time Raiker connects; any
  other value is kept encrypted in the vault, never in the server's row and
  never in an event.
* **Browser sign-in.** For a server that uses OAuth, Raiker follows the MCP
  authorization specification: it reads the server's protected-resource
  metadata (from the ``WWW-Authenticate`` header of a 401, or the well-known
  path), then its authorization server's metadata, registers itself as a
  client when the server allows dynamic registration (or uses a client ID the
  owner gives it, as in Claude's advanced settings), and opens the owner's
  browser with PKCE and the ``resource`` the token is for. The token is kept
  encrypted and refreshed when it expires.

Every metadata, registration and token URL is judged by the same endpoint
policy as the server itself before it is fetched, so a server cannot point
Raiker's sign-in at this machine's own network.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import os
import re
import secrets
import threading
import time
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore

HEADERS_PREFIX = "mcp_remote_headers:"
OAUTH_PREFIX = "mcp_oauth:"
ATTEMPT_SECONDS = 600
MAX_HEADERS = 16
MAX_HEADER_VALUE = 8_192
CLIENT_NAME = "Raiker"

_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}$")
_ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_BEARER_ENV = re.compile(r"^(Bearer\s+)\$\{([A-Za-z_][A-Za-z0-9_]*)\}$", re.IGNORECASE)
#: Headers the MCP session sets itself, or that would change how the request
#: travels rather than who it is from.
RESERVED_HEADERS = frozenset(
    {
        "host",
        "content-length",
        "content-type",
        "accept",
        "connection",
        "transfer-encoding",
        "upgrade",
        "te",
        "trailer",
        "keep-alive",
        "proxy-authorization",
        "proxy-connection",
        "mcp-session-id",
        "mcp-protocol-version",
        "last-event-id",
        "expect",
    }
)


class RemoteAuthError(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _vault(store: SQLiteStore) -> Any:
    from raiker.runtime.connector_ecosystem import ConnectorVault

    return ConnectorVault(store)


def _read(store: SQLiteStore, principal_id: str, key: str) -> dict[str, Any]:
    try:
        return dict(_vault(store).get(principal_id, key) or {})
    except ValueError:
        return {}


def _drop(store: SQLiteStore, principal_id: str, key: str) -> None:
    with store.connect() as connection:
        connection.execute(
            "DELETE FROM connector_credentials WHERE principal_id = ? AND connector_id = ?",
            (principal_id, key),
        )


# ── headers ────────────────────────────────────────────────────────────


def validate_header(name: str, value: str) -> str | None:
    """A refusal reason for one header, or ``None``."""
    if not _HEADER_NAME.fullmatch(name or ""):
        return "mcp_header_name_invalid"
    if name.lower() in RESERVED_HEADERS:
        return "mcp_header_reserved"
    if not value or len(value) > MAX_HEADER_VALUE or any(ch in value for ch in "\r\n\x00"):
        return "mcp_header_value_invalid"
    return None


def set_header(
    store: SQLiteStore, principal_id: str, server_id: str, name: str, value: str
) -> str | None:
    refused = validate_header(name, value)
    if refused:
        return refused
    current = _read(store, principal_id, HEADERS_PREFIX + server_id)
    existing = next((key for key in current if key.lower() == name.lower()), None)
    if existing is None and len(current) >= MAX_HEADERS:
        return "mcp_header_limit_reached"
    if existing is not None:
        del current[existing]
    current[name] = value
    _vault(store).put(principal_id, HEADERS_PREFIX + server_id, current)
    return None


def remove_header(store: SQLiteStore, principal_id: str, server_id: str, name: str) -> bool:
    current = _read(store, principal_id, HEADERS_PREFIX + server_id)
    existing = next((key for key in current if key.lower() == name.lower()), None)
    if existing is None:
        return False
    del current[existing]
    if current:
        _vault(store).put(principal_id, HEADERS_PREFIX + server_id, current)
    else:
        _drop(store, principal_id, HEADERS_PREFIX + server_id)
    return True


def header_view(store: SQLiteStore, principal_id: str, server_id: str) -> list[dict[str, str]]:
    """Header names and where each value comes from. Never a stored value."""
    out = []
    for name, value in sorted(_read(store, principal_id, HEADERS_PREFIX + server_id).items()):
        ref = _env_ref(str(value))
        out.append(
            {"name": name, "source": "environment", "variable": ref}
            if ref
            else {"name": name, "source": "stored"}
        )
    return out


def _env_ref(value: str) -> str | None:
    match = _ENV_REF.match(value) or _BEARER_ENV.match(value)
    if match is None:
        return None
    return match.group(match.lastindex or 1)


def _resolve(value: str) -> str | None:
    match = _BEARER_ENV.match(value)
    if match:
        found = os.environ.get(match.group(2), "")
        return f"{match.group(1)}{found}" if found else None
    match = _ENV_REF.match(value)
    if match:
        return os.environ.get(match.group(1)) or None
    return value


def forget_server(store: SQLiteStore, principal_id: str, server_id: str) -> None:
    """Everything stored for one server's authentication, when it is removed."""
    _drop(store, principal_id, HEADERS_PREFIX + server_id)
    _drop(store, principal_id, OAUTH_PREFIX + server_id)


def remote_headers(
    store: SQLiteStore | None, principal_id: str | None, server_id: str | None, auth_ref: str | None
) -> tuple[dict[str, str], str | None]:
    """Every header to send to one remote server, or a refusal reason.

    In order, later winning: the legacy ``auth_ref`` token, the owner's
    headers, then a signed-in account's current token.
    """
    headers: dict[str, str] = {}
    if auth_ref:
        token = os.environ.get(auth_ref)
        if not token:
            return {}, "mcp_remote_token_missing"
        headers["Authorization"] = f"Bearer {token}"
    if store is None or not principal_id or not server_id:
        return headers, None
    for name, value in _read(store, principal_id, HEADERS_PREFIX + server_id).items():
        if validate_header(name, "x") is not None:
            continue
        resolved = _resolve(str(value))
        if resolved is None:
            return {}, "mcp_remote_header_variable_missing"
        headers = {k: v for k, v in headers.items() if k.lower() != name.lower()}
        headers[name] = resolved
    if signed_in(store, principal_id, server_id):
        token = access_token(store, principal_id, server_id)
        if token is None:
            return {}, "mcp_remote_sign_in_expired"
        headers = {k: v for k, v in headers.items() if k.lower() != "authorization"}
        headers["Authorization"] = f"Bearer {token}"
    return headers, None


# ── browser sign-in ────────────────────────────────────────────────────


@dataclass
class _Attempt:
    principal_id: str
    server_id: str
    verifier: str
    redirect_uri: str
    resource: str
    token_endpoint: str
    client: dict[str, str]
    created: float


_ATTEMPTS: dict[str, _Attempt] = {}
_LOCK = threading.Lock()


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _checked(url: str) -> str:
    """*url*, once the endpoint policy allows Raiker to reach it."""
    from raiker.runtime.mcp_endpoint_policy import evaluate_endpoint

    trust = evaluate_endpoint(url, resolve=True)
    if not trust.allowed:
        raise RemoteAuthError(f"mcp_sign_in_url_refused:{trust.reason}")
    return url


def _get_json(http: httpx.Client, url: str) -> dict[str, Any] | None:
    try:
        response = http.get(_checked(url), headers={"Accept": "application/json"})
    except httpx.HTTPError:
        return None
    if response.status_code != 200:
        return None
    try:
        data = response.json()
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def canonical_resource(endpoint_url: str) -> str:
    """The server's URL as the token's ``resource`` (RFC 8707): no fragment, no trailing slash."""
    parts = urllib.parse.urlsplit(endpoint_url)
    path = parts.path.rstrip("/")
    return urllib.parse.urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), path, parts.query, "")
    )


def _resource_metadata_url(http: httpx.Client, endpoint_url: str) -> list[str]:
    """Where the protected-resource metadata may be, best first."""
    candidates: list[str] = []
    try:
        probe = http.post(
            _checked(endpoint_url),
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Accept": "application/json, text/event-stream"},
        )
        challenge = probe.headers.get("www-authenticate", "")
        match = re.search(r'resource_metadata="([^"]+)"', challenge)
        if match:
            candidates.append(match.group(1))
    except httpx.HTTPError:
        pass
    parts = urllib.parse.urlsplit(endpoint_url)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    if path:
        candidates.append(f"{origin}/.well-known/oauth-protected-resource{path}")
    candidates.append(f"{origin}/.well-known/oauth-protected-resource")
    return candidates


def _auth_server_metadata(http: httpx.Client, issuer: str) -> dict[str, Any] | None:
    parts = urllib.parse.urlsplit(issuer)
    origin = f"{parts.scheme}://{parts.netloc}"
    path = parts.path.rstrip("/")
    for url in (
        f"{origin}/.well-known/oauth-authorization-server{path}",
        f"{origin}/.well-known/openid-configuration{path}",
        f"{issuer.rstrip('/')}/.well-known/openid-configuration",
    ):
        found = _get_json(http, url)
        if found and found.get("authorization_endpoint") and found.get("token_endpoint"):
            return found
    return None


def discover(http: httpx.Client, endpoint_url: str) -> dict[str, Any]:
    """The server's OAuth setup: authorization server metadata and the scopes it asks for."""
    scopes: list[str] = []
    issuer: str | None = None
    for url in _resource_metadata_url(http, endpoint_url):
        found = _get_json(http, url)
        if (
            found
            and isinstance(found.get("authorization_servers"), list)
            and found["authorization_servers"]
        ):
            issuer = str(found["authorization_servers"][0])
            scopes = [str(s) for s in found.get("scopes_supported") or [] if isinstance(s, str)]
            break
    if issuer is None:
        # An older server that is its own authorization server.
        parts = urllib.parse.urlsplit(endpoint_url)
        issuer = f"{parts.scheme}://{parts.netloc}"
    metadata = _auth_server_metadata(http, issuer)
    if metadata is None:
        raise RemoteAuthError("mcp_sign_in_not_offered")
    methods = metadata.get("code_challenge_methods_supported")
    if isinstance(methods, list) and methods and "S256" not in methods:
        raise RemoteAuthError("mcp_sign_in_pkce_unsupported")
    return {"metadata": metadata, "scopes": scopes}


def _register(http: httpx.Client, metadata: dict[str, Any], redirect_uri: str) -> dict[str, str]:
    endpoint = metadata.get("registration_endpoint")
    if not isinstance(endpoint, str) or not endpoint:
        raise RemoteAuthError("mcp_sign_in_client_id_required")
    try:
        response = http.post(
            _checked(endpoint),
            json={
                "client_name": CLIENT_NAME,
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
            headers={"Accept": "application/json"},
        )
    except httpx.HTTPError as exc:
        raise RemoteAuthError("mcp_sign_in_registration_unreachable") from exc
    if response.status_code >= 400:
        raise RemoteAuthError("mcp_sign_in_registration_refused")
    data = response.json() if response.content else {}
    client_id = data.get("client_id") if isinstance(data, dict) else None
    if not isinstance(client_id, str) or not client_id:
        raise RemoteAuthError("mcp_sign_in_registration_invalid")
    client = {"client_id": client_id}
    if isinstance(data.get("client_secret"), str):
        client["client_secret"] = data["client_secret"]
    return client


def redirect_uri(base_url: str) -> str:
    """The callback on this machine; sign-in needs Raiker reached on the loopback address."""
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme != "http" or (parts.hostname or "") not in {"127.0.0.1", "localhost"}:
        raise RemoteAuthError("mcp_sign_in_needs_loopback")
    port = f":{parts.port}" if parts.port else ""
    return f"http://127.0.0.1{port}/api/mcp-oauth/callback"


def _directory_entry(endpoint_url: str) -> dict[str, Any] | None:
    from raiker.runtime.mcp_directory import directory

    wanted = canonical_resource(endpoint_url)
    return next((dict(e) for e in directory() if canonical_resource(e["url"]) == wanted), None)


def start(
    store: SQLiteStore,
    principal_id: str,
    server: dict[str, Any],
    base_url: str,
    *,
    client_id: str | None = None,
    client_secret: str | None = None,
    http: httpx.Client | None = None,
) -> str:
    """Begin signing in to one remote server; returns the URL the owner's browser opens."""
    if str(server.get("transport")) != "http" or not server.get("endpoint_url"):
        raise RemoteAuthError("mcp_sign_in_remote_only")
    endpoint_url = str(server["endpoint_url"])
    callback = redirect_uri(base_url)
    listed = _directory_entry(endpoint_url)
    if client_id and listed and listed.get("client"):
        # Remembered for the provider, so its other listed servers sign in too.
        from raiker.runtime.connector_oauth import SignInError, save_client

        with contextlib.suppress(SignInError, ValueError):
            save_client(store, principal_id, str(listed["client"]), client_id.strip(), client_secret)
    elif listed and listed.get("client"):
        # A provider without self-registration (Google): the client the owner
        # saved for that provider's built-in connectors signs this in too.
        from raiker.runtime.connector_oauth import client_for

        saved = client_for(store, principal_id, str(listed["client"]))
        if saved is None:
            raise RemoteAuthError(f"mcp_sign_in_client_required:{listed['client']}")
        client_id, client_secret = saved["client_id"], saved.get("client_secret")
    owned = http is None
    client_http = http or httpx.Client(timeout=15.0, follow_redirects=False)
    try:
        found = discover(client_http, endpoint_url)
        metadata = found["metadata"]
        if client_id:
            client = {
                "client_id": client_id.strip(),
                **({"client_secret": client_secret} if client_secret else {}),
            }
        else:
            client = _register(client_http, metadata, callback)
    finally:
        if owned:
            client_http.close()
    authorize = _checked(str(metadata["authorization_endpoint"]))
    token_endpoint = _checked(str(metadata["token_endpoint"]))
    verifier = _b64url(secrets.token_bytes(48))
    challenge = _b64url(hashlib.sha256(verifier.encode("ascii")).digest())
    state = _b64url(secrets.token_bytes(32))
    resource = canonical_resource(endpoint_url)
    now = time.monotonic()
    with _LOCK:
        for stale in [s for s, a in _ATTEMPTS.items() if now - a.created > ATTEMPT_SECONDS]:
            _ATTEMPTS.pop(stale, None)
        _ATTEMPTS[state] = _Attempt(
            principal_id,
            str(server["server_id"]),
            verifier,
            callback,
            resource,
            token_endpoint,
            client,
            now,
        )
    query = {
        "response_type": "code",
        "client_id": client["client_id"],
        "redirect_uri": callback,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": resource,
    }
    # A listed connector asks for the least scope it needs, not every scope
    # the server could grant (Gmail's list starts with full mailbox access).
    scopes = list(listed.get("scopes") or []) if listed else []
    if scopes or found["scopes"]:
        query["scope"] = " ".join(scopes or found["scopes"])
    if listed:
        query.update({str(k): str(v) for k, v in (listed.get("authorize_params") or {}).items()})
    separator = "&" if urllib.parse.urlsplit(authorize).query else "?"
    return f"{authorize}{separator}{urllib.parse.urlencode(query)}"


def _expires_at(payload: dict[str, Any]) -> str | None:
    seconds = payload.get("expires_in")
    if isinstance(seconds, (int, float)) and seconds > 0:
        return (datetime.now(UTC) + timedelta(seconds=int(seconds))).isoformat()
    return None


def _token_request(http: httpx.Client, url: str, form: dict[str, str]) -> dict[str, Any]:
    try:
        response = http.post(_checked(url), data=form, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise RemoteAuthError("mcp_sign_in_token_unreachable") from exc
    if response.status_code >= 400:
        raise RemoteAuthError("mcp_sign_in_token_refused")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RemoteAuthError("mcp_sign_in_token_invalid") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("access_token"), str):
        raise RemoteAuthError("mcp_sign_in_token_invalid")
    return payload


def complete(
    store: SQLiteStore,
    state: str,
    code: str | None,
    error: str | None = None,
    *,
    http: httpx.Client | None = None,
) -> str:
    """Finish a sign-in from the browser's return; returns the server id signed in to."""
    now = time.monotonic()
    with _LOCK:
        attempt = _ATTEMPTS.pop(state or "", None)
    if attempt is None or now - attempt.created > ATTEMPT_SECONDS:
        raise RemoteAuthError("mcp_sign_in_unknown_or_expired")
    if error:
        raise RemoteAuthError("mcp_sign_in_declined")
    if not code:
        raise RemoteAuthError("mcp_sign_in_code_missing")
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": attempt.redirect_uri,
        "client_id": attempt.client["client_id"],
        "code_verifier": attempt.verifier,
        "resource": attempt.resource,
        **(
            {"client_secret": attempt.client["client_secret"]}
            if attempt.client.get("client_secret")
            else {}
        ),
    }
    owned = http is None
    client_http = http or httpx.Client(timeout=20.0, follow_redirects=False)
    try:
        payload = _token_request(client_http, attempt.token_endpoint, form)
    finally:
        if owned:
            client_http.close()
    credential = {
        "access_token": payload["access_token"],
        "token_endpoint": attempt.token_endpoint,
        "resource": attempt.resource,
        **attempt.client,
    }
    if isinstance(payload.get("refresh_token"), str):
        credential["refresh_token"] = payload["refresh_token"]
    _vault(store).put(
        attempt.principal_id, OAUTH_PREFIX + attempt.server_id, credential, _expires_at(payload)
    )
    return attempt.server_id


def signed_in(store: SQLiteStore, principal_id: str, server_id: str) -> bool:
    return bool(_read(store, principal_id, OAUTH_PREFIX + server_id).get("access_token"))


def sign_out(store: SQLiteStore, principal_id: str, server_id: str) -> bool:
    was = signed_in(store, principal_id, server_id)
    _drop(store, principal_id, OAUTH_PREFIX + server_id)
    return was


def access_token(
    store: SQLiteStore, principal_id: str, server_id: str, *, http: httpx.Client | None = None
) -> str | None:
    """A current token for a signed-in server, refreshed when it has expired."""
    from raiker.runtime.connector_ecosystem import credential_status

    key = OAUTH_PREFIX + server_id
    credential = _read(store, principal_id, key)
    if not credential.get("access_token"):
        return None
    meta = _vault(store).metadata(principal_id, key) or {}
    if not meta.get("expires_at") or credential_status(meta.get("expires_at")) == "connected":
        return str(credential["access_token"])
    refresh = credential.get("refresh_token")
    if not refresh:
        return None
    form = {
        "grant_type": "refresh_token",
        "refresh_token": str(refresh),
        "client_id": str(credential.get("client_id", "")),
        "resource": str(credential.get("resource", "")),
        **(
            {"client_secret": str(credential["client_secret"])}
            if credential.get("client_secret")
            else {}
        ),
    }
    owned = http is None
    client_http = http or httpx.Client(timeout=20.0, follow_redirects=False)
    try:
        payload = _token_request(client_http, str(credential.get("token_endpoint", "")), form)
    except RemoteAuthError:
        return None
    finally:
        if owned:
            client_http.close()
    rotated = {**credential, "access_token": payload["access_token"]}
    if isinstance(payload.get("refresh_token"), str):
        rotated["refresh_token"] = payload["refresh_token"]
    _vault(store).put(principal_id, key, rotated, _expires_at(payload))
    return str(payload["access_token"])


def reset_attempts() -> None:
    """Forget every pending sign-in (tests only)."""
    with _LOCK:
        _ATTEMPTS.clear()
