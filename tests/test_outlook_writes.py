"""Outlook writes: refused unless approved, Graph-shaped requests, ids-only results."""

from __future__ import annotations

import json
from typing import Any

import pytest

from raiker.runtime import connector_writes as cw


class _FakeRead:
    _store = None
    _principal_id = None

    def credential_configured(self) -> bool:
        return True

    def egress_allowed(self) -> bool:
        return True

    def _token(self) -> str:
        return "tok"


def _service(calls: list[tuple[str, str, Any]], reply: dict[str, Any] | None = None) -> Any:
    def send(method: str, url: str, payload: Any, headers: dict[str, str]) -> dict[str, Any]:
        calls.append((method, url, payload))
        return {"status_code": 200, "body_text": json.dumps(reply) if reply is not None else ""}

    svc: Any = cw.OutlookWriteService.__new__(cw.OutlookWriteService)
    svc._read = _FakeRead()
    svc._send_fn = send
    return svc


@pytest.fixture
def routed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cw, "is_routed", lambda authority, cap: True)


def test_a_write_is_refused_without_an_approved_route() -> None:
    calls: list[tuple[str, str, Any]] = []
    for args in (
        {"operation": "send_message", "to": ["a@example.com"], "subject": "s", "body": "b"},
        {"operation": "delete_event", "event_id": "e1"},
    ):
        result = _service(calls).write(args)
        assert result["error"]["type"] == "approval_required"
    assert calls == []


def test_send_posts_to_sendmail_and_returns_no_text(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    result = _service(calls).write(
        {
            "operation": "send_message",
            "to": ["Ann <a@example.com>"],
            "cc": "c@example.com",
            "subject": "Hi",
            "body": "secret body",
        }
    )
    assert result == {"status": "success", "operation": "send_message", "recipients": 2}
    method, url, payload = calls[0]
    assert (method, url) == ("POST", "https://graph.microsoft.com/v1.0/me/sendMail")
    assert payload["message"]["toRecipients"] == [{"emailAddress": {"address": "a@example.com"}}]
    assert payload["message"]["body"] == {"contentType": "Text", "content": "secret body"}
    assert payload["saveToSentItems"] is True
    assert "secret body" not in json.dumps(result)


def test_draft_reply_and_forward(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    draft = _service(calls, {"id": "d1"}).write({"operation": "create_draft", "subject": "x"})
    assert draft["id"] == "d1" and calls[-1][1].endswith("/me/messages")
    _service(calls).write({"operation": "reply", "message_id": "AAMk=", "body": "thanks"})
    assert calls[-1][1].endswith("/me/messages/AAMk%3D/reply")
    assert calls[-1][2] == {"comment": "thanks"}
    refused = _service(calls).write({"operation": "forward", "message_id": "m1"})
    assert refused["error"]["type"] == "no_recipients"
    _service(calls).write({"operation": "forward", "message_id": "m1", "to": ["b@example.com"]})
    assert calls[-1][2]["toRecipients"] == [{"emailAddress": {"address": "b@example.com"}}]
    bad = _service(calls).write({"operation": "reply", "message_id": "../me", "body": "x"})
    assert bad["error"]["type"] == "invalid_message_id"


def test_calendar_writes(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    made = _service(calls, {"id": "ev1", "webLink": "https://outlook.live.com/x"}).write(
        {
            "operation": "create_event",
            "summary": "Lunch",
            "start": "2026-12-20T12:00:00",
            "end": "2026-12-20T13:00:00",
            "time_zone": "Europe/London",
            "attendees": ["a@example.com"],
        }
    )
    assert made["event_id"] == "ev1"
    body = calls[-1][2]
    assert body["subject"] == "Lunch"
    assert body["start"] == {"dateTime": "2026-12-20T12:00:00", "timeZone": "Europe/London"}
    assert body["attendees"][0]["type"] == "required"
    allday = _service(calls, {"id": "ev2"}).write(
        {"operation": "create_event", "summary": "Off", "start": "2026-12-24", "end": "2026-12-25"}
    )
    assert allday["status"] == "success" and calls[-1][2]["isAllDay"] is True
    _service(calls).write({"operation": "update_event", "event_id": "ev1", "location": "Cafe"})
    assert calls[-1][0] == "PATCH" and calls[-1][2] == {"location": {"displayName": "Cafe"}}
    _service(calls).write({"operation": "delete_event", "event_id": "ev1"})
    assert calls[-1][:2] == ("DELETE", "https://graph.microsoft.com/v1.0/me/events/ev1")
    _service(calls).write(
        {"operation": "respond_to_event", "event_id": "ev1", "response": "tentative"}
    )
    assert calls[-1][1].endswith("/events/ev1/tentativelyAccept")
    missing = _service(calls).write({"operation": "create_event", "summary": "x"})
    assert missing["error"]["type"] == "missing_fields"


def test_outlook_signs_in_with_write_scopes_for_any_account() -> None:
    from raiker.runtime.connector_oauth import PROVIDERS, TARGETS

    assert set(TARGETS) == {"outlook"}
    scopes = set(TARGETS["outlook"].scopes)
    assert {"Mail.ReadWrite", "Mail.Send", "Calendars.ReadWrite", "offline_access"} <= scopes
    # The common endpoint takes personal Outlook.com accounts as well as work ones.
    assert "/common/" in PROVIDERS["microsoft"].authorize_url
