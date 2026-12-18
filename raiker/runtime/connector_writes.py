# SPDX-License-Identifier: Apache-2.0
"""Governed writes for Gmail, Google Calendar and Slack.

The tools ``gmail_write``, ``gcal_write`` and ``slack_write`` each need the
owner's approval for every call, exactly as ``github_write`` does. A write
runs only when ``route_action`` dispatches it after that approval: a call
without the router's ``authority`` is refused here, whatever else is true.
Credential, sign-in and egress checks are the read connectors' own, so a
write reaches only the one fixed API host the owner signed in to.

Request URLs are built here from validated parts, never taken from the
model. Results carry ids and links only; the text that was sent stays out
of artifacts and events.
"""

from __future__ import annotations

import base64
import json
import os
import re
from collections.abc import Callable
from email.message import EmailMessage
from email.utils import getaddresses
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from raiker.runtime.authority.routed import is_routed
from raiker.runtime.connectors import (
    GCAL_HOST,
    GMAIL_HOST,
    SLACK_HOST,
    GcalConnectorService,
    GmailConnectorService,
    SlackConnectorService,
    _denied,
    _failed,
)
from raiker.runtime.executors.sandbox import (
    SandboxError,
    connector_egress_allowlist,
    get_url,
    post_json_url,
)

if TYPE_CHECKING:
    from raiker.storage.sqlite import SQLiteStore

#: (method, url, payload or None, headers) -> {"status", "body_text"}; injectable for tests.
SendFn = Callable[[str, str, "dict[str, Any] | None", dict[str, str]], dict[str, Any]]

GMAIL_OPERATIONS = ("create_draft", "send_message", "reply", "forward")
GCAL_OPERATIONS = ("create_event", "update_event", "delete_event", "respond_to_event")
SLACK_OPERATIONS = ("post_message",)

_ID = re.compile(r"^[A-Za-z0-9_@=.-]{1,256}$")
_CALENDAR_ID = re.compile(r"^[A-Za-z0-9_.@%+-]{1,256}$")
_SLACK_CHANNEL = re.compile(r"^[A-Z0-9]{8,24}$")
_SLACK_TS = re.compile(r"^\d{9,11}\.\d{1,8}$")
_MAX_BODY = 100_000
_MAX_RECIPIENTS = 50
_RESPONSES = ("accepted", "declined", "tentative")


def _send(
    method: str, url: str, payload: dict[str, Any] | None, headers: dict[str, str], host: str
) -> dict[str, Any]:
    allowlist = connector_egress_allowlist() | {host}
    if method == "GET":
        return get_url(
            url, egress_allowlist=allowlist, headers=headers, max_bytes=2_000_000, timeout=15.0
        )
    return post_json_url(
        url, payload or {}, egress_allowlist=allowlist, headers=headers, method=method
    )


def _refusal_for(exc: Exception, service: str) -> dict[str, Any]:
    reason = str(exc)
    if reason in {"http_error:401", "http_error:403"}:
        return _denied(
            "connector_write_scope_required",
            f"{service} refused the write. If this account was connected before Raiker could "
            f"send, reconnect {service} in Connections to allow it, then ask again.",
        )
    return _denied(f"connector_write_failed:{reason}"[:120], f"{service} write failed closed.")


def _recipients(value: Any) -> list[str]:
    raw = value if isinstance(value, list) else [value] if value else []
    out = [addr for _, addr in getaddresses([str(item) for item in raw]) if "@" in addr]
    return out[:_MAX_RECIPIENTS]


def _not_routed(authority: object | None, capability: str, service: str) -> dict[str, Any] | None:
    if is_routed(authority, capability):
        return None
    return _denied("approval_required", f"A {service} write runs only after the owner approves it.")


# ── Gmail ─────────────────────────────────────────────────────────────────────


class GmailWriteService:
    capability = "connector_gmail_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        *,
        principal_id: str | None = None,
        send_fn: SendFn | None = None,
    ) -> None:
        self._read = GmailConnectorService(workspace_root, store, principal_id=principal_id)
        self._send_fn = send_fn

    def _call(
        self, method: str, path: str, payload: dict[str, Any] | None, token: str
    ) -> dict[str, Any]:
        url = f"https://{GMAIL_HOST}/gmail/v1/users/me/{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "raiker-connector",
        }
        if self._send_fn is not None:
            return self._send_fn(method, url, payload, headers)
        return _send(method, url, payload, headers, GMAIL_HOST)

    def write(
        self, arguments: dict[str, Any], *, authority: object | None = None
    ) -> dict[str, Any]:
        operation = str(arguments.get("operation") or "").strip()
        if operation not in GMAIL_OPERATIONS:
            return _failed(
                "unsupported_operation", f"operation must be one of {list(GMAIL_OPERATIONS)}."
            )
        refused = _not_routed(authority, self.capability, "Gmail")
        if refused is not None:
            return refused
        if not self._read.credential_configured():
            return _denied("connector_not_configured", "Gmail is not connected.")
        if not self._read.egress_allowed():
            return _denied(
                "connector_egress_denied", f"{GMAIL_HOST} is not allowed for connectors."
            )
        token = self._read._token()
        if not token:
            return _denied("connector_reauth_required", "Gmail needs you to sign in again.")
        body = str(arguments.get("body") or "")
        if len(body) > _MAX_BODY:
            return _failed("body_too_long", f"body is limited to {_MAX_BODY} characters.")
        message = EmailMessage()
        thread_id: str | None = None
        try:
            if operation in ("reply", "forward"):
                original_id = str(arguments.get("message_id") or "").strip()
                if not _ID.match(original_id):
                    return _failed("invalid_message_id", "message_id must be a Gmail message id.")
                original = json.loads(
                    self._call(
                        "GET",
                        f"messages/{original_id}?format=metadata&metadataHeaders=Subject"
                        "&metadataHeaders=From&metadataHeaders=Message-ID&metadataHeaders=References"
                        "&metadataHeaders=Date&metadataHeaders=To",
                        None,
                        token,
                    ).get("body_text")
                    or "{}"
                )
                headers = {
                    str(h.get("name")): str(h.get("value"))
                    for h in (original.get("payload") or {}).get("headers", [])
                    if isinstance(h, dict)
                }
                subject = headers.get("Subject", "")
                if operation == "reply":
                    thread_id = str(original.get("threadId") or "") or None
                    to = _recipients(arguments.get("to")) or _recipients(headers.get("From"))
                    message["Subject"] = (
                        subject if subject.lower().startswith("re:") else f"Re: {subject}"
                    )
                    if headers.get("Message-ID"):
                        message["In-Reply-To"] = headers["Message-ID"]
                        message["References"] = (
                            headers.get("References", "") + " " + headers["Message-ID"]
                        ).strip()
                    message.set_content(body)
                else:
                    to = _recipients(arguments.get("to"))
                    message["Subject"] = (
                        subject if subject.lower().startswith("fwd:") else f"Fwd: {subject}"
                    )
                    raw = json.loads(
                        self._call("GET", f"messages/{original_id}?format=raw", None, token).get(
                            "body_text"
                        )
                        or "{}"
                    )
                    original_bytes = base64.urlsafe_b64decode(str(raw.get("raw") or "") + "==")
                    message.set_content(body or "Forwarded message attached.")
                    message.add_attachment(
                        original_bytes,
                        maintype="message",
                        subtype="rfc822",
                        filename="forwarded.eml",
                    )
            else:
                to = _recipients(arguments.get("to"))
                message["Subject"] = str(arguments.get("subject") or "")[:500]
                message.set_content(body)
            if not to and operation != "create_draft":
                return _failed("no_recipients", "to must name at least one email address.")
            if to:
                message["To"] = ", ".join(to)
            for field in ("cc", "bcc"):
                extra = _recipients(arguments.get(field))
                if extra:
                    message[field.capitalize()] = ", ".join(extra)
            raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
            payload: dict[str, Any] = {"raw": raw_message}
            if thread_id:
                payload["threadId"] = thread_id
            if operation == "create_draft":
                result = self._call("POST", "drafts", {"message": payload}, token)
            else:
                result = self._call("POST", "messages/send", payload, token)
        except SandboxError as exc:
            return _refusal_for(exc, "Gmail")
        except (ValueError, TypeError):
            return _failed("connector_bad_response", "Gmail returned an unreadable response.")
        data = json.loads(result.get("body_text") or "{}")
        sent = data.get("message") if operation == "create_draft" else data
        return {
            "status": "success",
            "operation": operation,
            "id": data.get("id"),
            "message_id": (sent or {}).get("id"),
            "thread_id": (sent or {}).get("threadId"),
            "recipients": len(to)
            + len(_recipients(arguments.get("cc")))
            + len(_recipients(arguments.get("bcc"))),
        }


# ── Google Calendar ───────────────────────────────────────────────────────────


def _event_body(arguments: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {}
    for key in ("summary", "description", "location"):
        if arguments.get(key) is not None:
            body[key] = str(arguments[key])[:8000]
    for key in ("start", "end"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            # A date alone is an all-day event; anything else is an RFC 3339 time.
            body[key] = (
                {"date": value}
                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)
                else {"dateTime": value}
            )
            if arguments.get("time_zone") and "dateTime" in body[key]:
                body[key]["timeZone"] = str(arguments["time_zone"])
    attendees = _recipients(arguments.get("attendees"))
    if attendees:
        body["attendees"] = [{"email": email} for email in attendees]
    return body


class GcalWriteService:
    capability = "connector_gcal_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        *,
        principal_id: str | None = None,
        send_fn: SendFn | None = None,
    ) -> None:
        self._read = GcalConnectorService(workspace_root, store, principal_id=principal_id)
        self._send_fn = send_fn

    def _token(self) -> str:
        from raiker.runtime.connector_oauth import access_token
        from raiker.runtime.connectors import GCAL_TOKEN_ENV

        return (
            access_token(self._read._store, self._read._principal_id, "gcal")
            or os.environ.get(GCAL_TOKEN_ENV, "").strip()
        )

    def _call(
        self, method: str, path: str, payload: dict[str, Any] | None, token: str
    ) -> dict[str, Any]:
        url = f"https://{GCAL_HOST}/calendar/v3/{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "raiker-connector",
        }
        if self._send_fn is not None:
            return self._send_fn(method, url, payload, headers)
        return _send(method, url, payload, headers, GCAL_HOST)

    def write(
        self, arguments: dict[str, Any], *, authority: object | None = None
    ) -> dict[str, Any]:
        operation = str(arguments.get("operation") or "").strip()
        if operation not in GCAL_OPERATIONS:
            return _failed(
                "unsupported_operation", f"operation must be one of {list(GCAL_OPERATIONS)}."
            )
        refused = _not_routed(authority, self.capability, "Google Calendar")
        if refused is not None:
            return refused
        calendar_id = str(arguments.get("calendar_id") or "primary").strip()
        if not _CALENDAR_ID.match(calendar_id):
            return _failed("invalid_calendar_id", "calendar_id is not a calendar id.")
        event_id = str(arguments.get("event_id") or "").strip()
        if operation != "create_event" and not _ID.match(event_id):
            return _failed("invalid_event_id", "event_id is required and must be an event id.")
        if not self._read.credential_configured():
            return _denied("connector_not_configured", "Google Calendar is not connected.")
        if not self._read.egress_allowed():
            return _denied("connector_egress_denied", f"{GCAL_HOST} is not allowed for connectors.")
        token = self._token()
        if not token:
            return _denied(
                "connector_reauth_required", "Google Calendar needs you to sign in again."
            )
        events = f"calendars/{quote(calendar_id, safe='')}/events"
        notify = (
            "?sendUpdates=all" if arguments.get("notify_attendees", True) else "?sendUpdates=none"
        )
        try:
            if operation == "create_event":
                body = _event_body(arguments)
                if not body.get("summary") or "start" not in body or "end" not in body:
                    return _failed("missing_fields", "create_event needs summary, start and end.")
                result = self._call("POST", f"{events}{notify}", body, token)
            elif operation == "update_event":
                body = _event_body(arguments)
                if not body:
                    return _failed("nothing_to_change", "Give at least one field to change.")
                result = self._call(
                    "PATCH", f"{events}/{quote(event_id, safe='')}{notify}", body, token
                )
            elif operation == "delete_event":
                result = self._call(
                    "DELETE", f"{events}/{quote(event_id, safe='')}{notify}", None, token
                )
            else:
                response = str(arguments.get("response") or "").strip()
                if response not in _RESPONSES:
                    return _failed(
                        "invalid_response", f"response must be one of {list(_RESPONSES)}."
                    )
                event = json.loads(
                    self._call("GET", f"{events}/{quote(event_id, safe='')}", None, token).get(
                        "body_text"
                    )
                    or "{}"
                )
                attendees = [a for a in event.get("attendees") or [] if isinstance(a, dict)]
                mine = [a for a in attendees if a.get("self")]
                if not mine:
                    return _failed("not_invited", "You are not an attendee of this event.")
                for attendee in mine:
                    attendee["responseStatus"] = response
                result = self._call(
                    "PATCH",
                    f"{events}/{quote(event_id, safe='')}{notify}",
                    {"attendees": attendees},
                    token,
                )
        except SandboxError as exc:
            return _refusal_for(exc, "Google Calendar")
        except (ValueError, TypeError):
            return _failed(
                "connector_bad_response", "Google Calendar returned an unreadable response."
            )
        data = json.loads(result.get("body_text") or "{}") if result.get("body_text") else {}
        return {
            "status": "success",
            "operation": operation,
            "calendar_id": calendar_id,
            "event_id": data.get("id") or event_id or None,
            "html_link": data.get("htmlLink"),
        }


# ── Slack ─────────────────────────────────────────────────────────────────────


class SlackWriteService:
    capability = "connector_slack_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        *,
        principal_id: str | None = None,
        send_fn: SendFn | None = None,
    ) -> None:
        self._read = SlackConnectorService(workspace_root, store, principal_id=principal_id)
        self._send_fn = send_fn

    def write(
        self, arguments: dict[str, Any], *, authority: object | None = None
    ) -> dict[str, Any]:
        from raiker.runtime.connectors import SLACK_TOKEN_ENV

        operation = str(arguments.get("operation") or "post_message").strip()
        if operation not in SLACK_OPERATIONS:
            return _failed(
                "unsupported_operation", f"operation must be one of {list(SLACK_OPERATIONS)}."
            )
        refused = _not_routed(authority, self.capability, "Slack")
        if refused is not None:
            return refused
        channel = str(arguments.get("channel") or "").strip()
        if not _SLACK_CHANNEL.match(channel):
            return _failed(
                "invalid_channel", "channel must be a Slack channel id such as C0123456789."
            )
        text = str(arguments.get("text") or "").strip()
        if not text or len(text) > 40_000:
            return _failed("invalid_text", "text must be 1 to 40,000 characters.")
        thread_ts = str(arguments.get("thread_ts") or "").strip()
        if thread_ts and not _SLACK_TS.match(thread_ts):
            return _failed("invalid_thread_ts", "thread_ts must be a Slack message timestamp.")
        if not self._read.credential_configured():
            return _denied(
                "connector_not_configured", f"Slack is not connected ({SLACK_TOKEN_ENV})."
            )
        if not self._read.egress_allowed():
            return _denied(
                "connector_egress_denied", f"{SLACK_HOST} is not allowed for connectors."
            )
        token = os.environ.get(SLACK_TOKEN_ENV, "").strip()
        url = f"https://{SLACK_HOST}/api/chat.postMessage"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "raiker-connector",
        }
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if thread_ts:
            payload["thread_ts"] = thread_ts
        try:
            result = (
                self._send_fn("POST", url, payload, headers)
                if self._send_fn is not None
                else _send("POST", url, payload, headers, SLACK_HOST)
            )
            data = json.loads(result.get("body_text") or "{}")
        except SandboxError as exc:
            return _refusal_for(exc, "Slack")
        except (ValueError, TypeError):
            return _failed("connector_bad_response", "Slack returned an unreadable response.")
        if not data.get("ok"):
            error = str(data.get("error") or "unknown")[:60]
            if error in {"missing_scope", "not_allowed_token_type", "not_in_channel"}:
                return _denied(
                    f"slack_{error}", "Slack refused: the token needs chat:write and the channel."
                )
            return _denied(f"slack_{error}", "Slack refused the message.")
        return {
            "status": "success",
            "operation": operation,
            "channel": channel,
            "ts": data.get("ts"),
        }
