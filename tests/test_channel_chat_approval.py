"""Approving a request from the owner's own chat (KNOWN_LIMITS → channels).

Modelled on a reference agent's ``gateway/approval_actor.py``: an approval belongs to
the person whose message started the turn that raised it, so only that person's
chat is told, and only they can answer. Raiker's own rules on top: approval
responses are separately enabled per pairing, an answer must name the exact
single-use code Raiker sent, and critical approvals and connector writes are
never answered from a chat.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.contracts.models import AgentResponse
from raiker.storage.sqlite import SQLiteStore
from tests.factories import tool_action
from tests.test_channel_inbound_dedup import HEADERS, TELEGRAM, _update
from tests.test_channel_telegram_reply import _Sent
from tests.test_channel_telegram_reply import telegram as telegram  # noqa: F401 - fixture


def _relay_on(ws: Path, enabled: bool = True) -> None:
    store = SQLiteStore(ws)
    pairing = store.get_channel_pairing_by_connector("channel.telegram")
    assert pairing is not None
    store.set_channel_pairing_routing(
        str(pairing["pairing_id"]),
        routing_mode="new_turn",
        target_session_id=None,
        owner_sender_id="4242",
        approval_relay_enabled=enabled,
    )


def _parks(monkeypatch: pytest.MonkeyPatch, *, critical: bool = False) -> None:
    """The turn a message starts stops on one approval for writing a file."""

    async def submit(self: object, envelope: Any) -> AgentResponse:
        ws = self.workspace_root  # type: ignore[attr-defined]
        store = SQLiteStore(ws)
        store.create_session(envelope.session_id, str(ws), user_id=store.principal_user_id("principal_owner"))
        store.insert_turn(envelope.session_id, envelope.turn_id, envelope.prompt.text)
        action = tool_action(
            "write_file", {"path": "notes.txt", "text": "x"},
            risk_level="critical" if critical else "high", requires_approval=True,
        )
        store.insert_tool_action(action, session_id=envelope.session_id, turn_id=envelope.turn_id,
                                 status="approval_required")
        store.insert_approval(f"appr_{envelope.turn_id}", action, critical=critical)
        return AgentResponse(request_id=envelope.request_id, session_id=envelope.session_id,
                             turn_id=envelope.turn_id, status="needs_approval", message="Waiting on your approval.")

    monkeypatch.setattr("raiker.gateway.agent_gateway.AgentGateway.submit_prompt_async", submit)


def _code(text: str) -> str:
    found = re.search(r"approve (chr_[A-Za-z0-9_-]+)", text)
    assert found, text
    return found.group(1)


def _pending(ws: Path) -> list[dict[str, Any]]:
    return SQLiteStore(ws).list_approvals("pending")


def test_the_owners_chat_is_asked_and_their_exact_answer_decides(
    telegram: tuple[Path, TestClient], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    ws, client = telegram
    _relay_on(ws)
    _parks(monkeypatch)

    started = client.post(TELEGRAM, headers=HEADERS, json=_update(10, "tidy my notes"))

    assert started.status_code == 200, started.text
    (asked,) = _Sent.bodies
    assert asked["chat_id"] == "4242" and "write_file" in asked["text"]
    code = _code(asked["text"])
    (first,) = _pending(ws)

    # A bare "approve" is an ordinary message (a turn of its own, answering
    # nothing); another sender's exact answer is not taken either.
    client.post(TELEGRAM, headers=HEADERS, json=_update(11, "approve"))
    client.post(TELEGRAM, headers=HEADERS, json=_update(12, f"approve {code}", sender=5151))
    assert first["approval_id"] in {row["approval_id"] for row in _pending(ws)}

    denied = client.post(TELEGRAM, headers=HEADERS, json=_update(13, f"Deny {code}"))

    assert denied.status_code == 200, denied.text
    assert denied.json()["reason_code"] == "approval_relay_denied"
    assert first["approval_id"] not in {row["approval_id"] for row in _pending(ws)}
    assert _Sent.bodies[-1]["text"].startswith("Denied.")
    # The code is single-use.
    again = client.post(TELEGRAM, headers=HEADERS, json=_update(14, f"approve {code}"))
    assert again.json()["reason_code"] == "channel_approval_relay_mismatch"


def test_nothing_is_offered_while_approval_responses_are_off(
    telegram: tuple[Path, TestClient], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    ws, client = telegram
    _relay_on(ws, enabled=False)
    _parks(monkeypatch)

    client.post(TELEGRAM, headers=HEADERS, json=_update(20, "tidy my notes"))

    assert _Sent.bodies == []
    assert len(_pending(ws)) == 1


def test_a_critical_approval_is_named_but_never_answerable_from_chat(
    telegram: tuple[Path, TestClient], monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    ws, client = telegram
    _relay_on(ws)
    _parks(monkeypatch, critical=True)

    client.post(TELEGRAM, headers=HEADERS, json=_update(30, "tidy my notes"))

    (asked,) = _Sent.bodies
    assert "approve this in Raiker" in asked["text"]
    assert "chr_" not in asked["text"]
    assert len(_pending(ws)) == 1
