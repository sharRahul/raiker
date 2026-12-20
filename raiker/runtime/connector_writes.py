# SPDX-License-Identifier: Apache-2.0
"""Governed writes for Outlook mail and calendar (Microsoft Graph).

The tool ``outlook_write`` needs the owner's approval for every call. A write
runs only when ``route_action`` dispatches it after that approval: a call
without the router's ``authority`` is refused here, whatever else is true.
Credential, sign-in and egress checks are the Outlook read's own, so a write
reaches only ``graph.microsoft.com`` for the account the owner signed in to —
a personal Outlook.com / Hotmail / Live account or a work one.

Request URLs are built here from validated parts, never taken from the
model. Results carry ids only; the text that was sent stays out of artifacts
and events.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from email.utils import getaddresses
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from raiker.runtime.authority.routed import is_routed
from raiker.runtime.connectors import (
    OUTLOOK_HOST,
    OutlookConnectorService,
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

MAIL_OPERATIONS = ("create_draft", "send_message", "reply", "forward")
CALENDAR_OPERATIONS = ("create_event", "update_event", "delete_event", "respond_to_event")
OUTLOOK_OPERATIONS = MAIL_OPERATIONS + CALENDAR_OPERATIONS

_ID = re.compile(r"^[A-Za-z0-9_=+/-]{1,512}$")
_MAX_BODY = 100_000
_MAX_RECIPIENTS = 50
#: Graph's verb for each answer to an invitation.
_RESPONSES = {"accepted": "accept", "declined": "decline", "tentative": "tentativelyAccept"}


def _send(method: str, url: str, payload: dict[str, Any] | None, headers: dict[str, str]) -> dict[str, Any]:
    allowlist = connector_egress_allowlist() | {OUTLOOK_HOST}
    if method == "GET":
        return get_url(url, egress_allowlist=allowlist, headers=headers, max_bytes=2_000_000, timeout=15.0)
    return post_json_url(url, payload or {}, egress_allowlist=allowlist, headers=headers, method=method)


def _refusal_for(exc: Exception) -> dict[str, Any]:
    reason = str(exc)
    if reason in {"http_error:401", "http_error:403"}:
        return _denied(
            "connector_write_scope_required",
            "Outlook refused the write. If this account was connected before Raiker could "
            "send, reconnect Outlook in Connections to allow it, then ask again.",
        )
    return _denied(f"connector_write_failed:{reason}"[:120], "Outlook write failed closed.")


def _recipients(value: Any) -> list[str]:
    raw = value if isinstance(value, list) else [value] if value else []
    out = [addr for _, addr in getaddresses([str(item) for item in raw]) if "@" in addr]
    return out[:_MAX_RECIPIENTS]


def _addresses(value: Any) -> list[dict[str, Any]]:
    return [{"emailAddress": {"address": addr}} for addr in _recipients(value)]


def _event_body(arguments: dict[str, Any]) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if arguments.get("summary") is not None:
        body["subject"] = str(arguments["summary"])[:500]
    if arguments.get("description") is not None:
        body["body"] = {"contentType": "Text", "content": str(arguments["description"])[:8000]}
    if arguments.get("location") is not None:
        body["location"] = {"displayName": str(arguments["location"])[:500]}
    zone = str(arguments.get("time_zone") or "UTC")
    for key in ("start", "end"):
        value = arguments.get(key)
        if isinstance(value, str) and value:
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                # A date alone is an all-day event, which Graph marks by flag.
                body["isAllDay"] = True
                value = f"{value}T00:00:00"
            body[key] = {"dateTime": value, "timeZone": zone}
    attendees = _recipients(arguments.get("attendees"))
    if attendees:
        body["attendees"] = [
            {"emailAddress": {"address": email}, "type": "required"} for email in attendees
        ]
    return body


class OutlookWriteService:
    capability = "connector_outlook_runtime"

    def __init__(
        self,
        workspace_root: str | Path,
        store: SQLiteStore,
        *,
        principal_id: str | None = None,
        send_fn: SendFn | None = None,
    ) -> None:
        self._read = OutlookConnectorService(workspace_root, store, principal_id=principal_id)
        self._send_fn = send_fn

    def _call(self, method: str, path: str, payload: dict[str, Any] | None, token: str) -> dict[str, Any]:
        url = f"https://{OUTLOOK_HOST}/v1.0/me/{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "raiker-connector",
        }
        if self._send_fn is not None:
            return self._send_fn(method, url, payload, headers)
        return _send(method, url, payload, headers)

    def write(self, arguments: dict[str, Any], *, authority: object | None = None) -> dict[str, Any]:
        operation = str(arguments.get("operation") or "").strip()
        if operation not in OUTLOOK_OPERATIONS:
            return _failed("unsupported_operation", f"operation must be one of {list(OUTLOOK_OPERATIONS)}.")
        if not is_routed(authority, self.capability):
            return _denied("approval_required", "An Outlook write runs only after the owner approves it.")
        if not self._read.credential_configured():
            return _denied("connector_not_configured", "Outlook is not connected.")
        if not self._read.egress_allowed():
            return _denied("connector_egress_denied", f"{OUTLOOK_HOST} is not allowed for connectors.")
        token = self._read._token()
        if not token:
            return _denied("connector_reauth_required", "Outlook needs you to sign in again.")
        try:
            if operation in MAIL_OPERATIONS:
                return self._mail(operation, arguments, token)
            return self._calendar(operation, arguments, token)
        except SandboxError as exc:
            return _refusal_for(exc)
        except (ValueError, TypeError):
            return _failed("connector_bad_response", "Outlook returned an unreadable response.")

    def _mail(self, operation: str, arguments: dict[str, Any], token: str) -> dict[str, Any]:
        body = str(arguments.get("body") or "")
        if len(body) > _MAX_BODY:
            return _failed("body_too_long", f"body is limited to {_MAX_BODY} characters.")
        to = _addresses(arguments.get("to"))
        cc = _addresses(arguments.get("cc"))
        bcc = _addresses(arguments.get("bcc"))
        recipients = len(to) + len(cc) + len(bcc)
        if operation in ("reply", "forward"):
            message_id = str(arguments.get("message_id") or "").strip()
            if not _ID.match(message_id):
                return _failed("invalid_message_id", "message_id must be an Outlook message id.")
            if operation == "forward" and not to:
                return _failed("no_recipients", "to must name at least one email address.")
            payload: dict[str, Any] = {"comment": body}
            extra: dict[str, Any] = {}
            if to:
                extra["toRecipients"] = to
            if cc:
                extra["ccRecipients"] = cc
            if bcc:
                extra["bccRecipients"] = bcc
            if operation == "forward":
                payload["toRecipients"] = to
                if cc or bcc:
                    payload["message"] = {k: v for k, v in extra.items() if k != "toRecipients"}
            elif extra:
                payload["message"] = extra
            self._call("POST", f"messages/{quote(message_id, safe='')}/{operation}", payload, token)
            return {
                "status": "success",
                "operation": operation,
                "message_id": message_id,
                "recipients": recipients,
            }
        if operation == "send_message" and not to:
            return _failed("no_recipients", "to must name at least one email address.")
        message: dict[str, Any] = {
            "subject": str(arguments.get("subject") or "")[:500],
            "body": {"contentType": "Text", "content": body},
            "toRecipients": to,
        }
        if cc:
            message["ccRecipients"] = cc
        if bcc:
            message["bccRecipients"] = bcc
        if operation == "create_draft":
            result = self._call("POST", "messages", message, token)
            data = json.loads(result.get("body_text") or "{}")
            return {
                "status": "success",
                "operation": operation,
                "id": data.get("id"),
                "message_id": data.get("id"),
                "recipients": recipients,
            }
        self._call("POST", "sendMail", {"message": message, "saveToSentItems": True}, token)
        return {"status": "success", "operation": operation, "recipients": recipients}

    def _calendar(self, operation: str, arguments: dict[str, Any], token: str) -> dict[str, Any]:
        event_id = str(arguments.get("event_id") or "").strip()
        if operation != "create_event" and not _ID.match(event_id):
            return _failed("invalid_event_id", "event_id is required and must be an Outlook event id.")
        path = f"events/{quote(event_id, safe='')}"
        if operation == "create_event":
            body = _event_body(arguments)
            if not body.get("subject") or "start" not in body or "end" not in body:
                return _failed("missing_fields", "create_event needs summary, start and end.")
            result = self._call("POST", "events", body, token)
        elif operation == "update_event":
            body = _event_body(arguments)
            if not body:
                return _failed("nothing_to_change", "Give at least one field to change.")
            result = self._call("PATCH", path, body, token)
        elif operation == "delete_event":
            result = self._call("DELETE", path, None, token)
        else:
            verb = _RESPONSES.get(str(arguments.get("response") or "").strip())
            if verb is None:
                return _failed("invalid_response", f"response must be one of {list(_RESPONSES)}.")
            result = self._call(
                "POST",
                f"{path}/{verb}",
                {"comment": str(arguments.get("comment") or "")[:2000], "sendResponse": True},
                token,
            )
        data = json.loads(result.get("body_text") or "{}") if result.get("body_text") else {}
        return {
            "status": "success",
            "operation": operation,
            "event_id": data.get("id") or event_id or None,
            "web_link": data.get("webLink"),
        }
