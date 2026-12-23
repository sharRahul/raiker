from __future__ import annotations

import hashlib
import secrets
import time
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request, status
from pydantic import Field

from raiker.api.refusals import refusal
from raiker.api.schemas import StrictRequest, serialize_dto
from raiker.api.sessions import ApiSessionStore
from raiker.api.wire.settings import TraySession
from raiker.app.tray import TRAY_SESSION_SECONDS
from raiker.storage.sqlite import SQLiteStore

router = APIRouter()


class TraySessionRequest(StrictRequest):
    secret: str = Field(min_length=1, max_length=512)


def arm_tray_bootstrap(app: FastAPI) -> str:
    """A new one-time secret for this process's own tray. No route calls this."""
    secret = secrets.token_urlsafe(32)
    app.state.tray_bootstrap_digest = hashlib.sha256(secret.encode()).hexdigest()
    app.state.tray_bootstrap_expires = float("inf")
    app.state.tray_bootstrap_used = False
    return secret


@router.post("/api/tray/session")
def exchange_tray_session(body: TraySessionRequest, request: Request) -> dict[str, object]:
    # BUG-358 — the tray is a process on this computer; its one-time secret is
    # never exchanged from anywhere else, whatever it is.
    from raiker.api.routes_instances import _require_loopback

    _require_loopback(request)
    expected = getattr(request.app.state, "tray_bootstrap_digest", None)
    expires = float(getattr(request.app.state, "tray_bootstrap_expires", 0.0))
    used = bool(getattr(request.app.state, "tray_bootstrap_used", False))
    supplied = hashlib.sha256(body.secret.encode()).hexdigest()
    if used or time.monotonic() > expires or not isinstance(expected, str) or not secrets.compare_digest(supplied, expected):
        raise refusal(status.HTTP_401_UNAUTHORIZED, "tray_bootstrap_invalid")
    sessions = ApiSessionStore(Path(request.app.state.workspace_root))
    previous_id = getattr(request.app.state, "tray_session_id", None)
    if previous_id is not None:
        # An expired tray session may be renewed. One the owner revoked, even
        # after it expired, stays signed out until the host starts again.
        previous = sessions.get_by_session_id(previous_id)
        if previous is None or previous.revoked:
            raise refusal(status.HTTP_401_UNAUTHORIZED, "tray_bootstrap_invalid")
    principals = [
        principal
        for principal in SQLiteStore(request.app.state.workspace_root).list_principals()  # type: ignore[attr-defined]
        if principal.get("principal_type") == "human" and "rl_owner" in principal.get("role_ids", ())
    ]
    if len(principals) != 1:
        raise refusal(status.HTTP_409_CONFLICT, "tray_owner_unavailable")
    request.app.state.tray_bootstrap_used = True
    token, session = sessions.create_session(
        str(principals[0]["principal_id"]),
        scopes=("host_control",),
        expires_in_seconds=TRAY_SESSION_SECONDS,
        absolute_expires_in_seconds=TRAY_SESSION_SECONDS,
        scope="host_control",
        device_label="Raiker native tray",
    )
    request.app.state.tray_session_id = session.session_id
    answer: TraySession = {"token": token, "expires_at": session.expires_at, "scope": session.scope}
    return serialize_dto(answer)
