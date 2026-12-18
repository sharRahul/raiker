"""Gmail, Calendar and Slack writes: refused unless approved, ids-only results."""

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


def _service(cls: type, calls: list[tuple[str, str, Any]], reply: dict[str, Any]) -> Any:
    def send(method: str, url: str, payload: Any, headers: dict[str, str]) -> dict[str, Any]:
        calls.append((method, url, payload))
        return {"status_code": 200, "body_text": json.dumps(reply)}

    svc = cls.__new__(cls)
    svc._read = _FakeRead()
    svc._send_fn = send
    if cls is cw.GcalWriteService:
        svc._token = lambda: "tok"
    return svc


@pytest.fixture
def routed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cw, "is_routed", lambda authority, cap: True)
    monkeypatch.setenv("RAIKER_SLACK_TOKEN", "xoxb-test")


def test_writes_are_refused_without_an_approved_route() -> None:
    calls: list[tuple[str, str, Any]] = []
    for cls, args in (
        (
            cw.GmailWriteService,
            {"operation": "send_message", "to": ["a@example.com"], "subject": "s", "body": "b"},
        ),
        (cw.GcalWriteService, {"operation": "delete_event", "event_id": "e1"}),
        (cw.SlackWriteService, {"channel": "C0123456789", "text": "hi"}),
    ):
        result = _service(cls, calls, {}).write(args)
        assert result["status"] != "success"
        assert result["error"]["type"] == "approval_required"
    assert calls == []


def test_gmail_send_returns_ids_only(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    svc = _service(cw.GmailWriteService, calls, {"id": "m1", "threadId": "t1"})
    result = svc.write(
        {
            "operation": "send_message",
            "to": ["a@example.com"],
            "subject": "Hi",
            "body": "secret body",
        }
    )
    assert result["status"] == "success"
    assert calls[0][0] == "POST" and calls[0][1].endswith("messages/send")
    assert result.get("id") == "m1" or result.get("message_id") == "m1"
    assert "secret body" not in repr(result)


def test_gcal_create_needs_times_and_makes_all_day_events(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    svc = _service(cw.GcalWriteService, calls, {"id": "ev1"})
    assert svc.write({"operation": "create_event", "summary": "x"})["status"] != "success"
    result = svc.write(
        {"operation": "create_event", "summary": "Off", "start": "2026-12-24", "end": "2026-12-25"}
    )
    assert result["status"] == "success"
    assert calls[-1][2]["start"] == {"date": "2026-12-24"}


def test_slack_rejects_bad_channel_and_posts(routed: None) -> None:
    calls: list[tuple[str, str, Any]] = []
    svc = _service(cw.SlackWriteService, calls, {"ok": True, "ts": "1.2", "channel": "C0123456789"})
    assert svc.write({"channel": "#general", "text": "hi"})["error"]["type"] == "invalid_channel"
    result = svc.write({"channel": "C0123456789", "text": "hi"})
    assert result["status"] == "success"
    assert calls[-1][1].endswith("chat.postMessage")
