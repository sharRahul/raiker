"""MCP form elicitation: a connected server asks the owner a question mid-call.

Rules under test (``raiker/runtime/mcp_elicitation.py``): only the flat form the
specification allows; never a field that looks like a secret; answers checked
against the form; an unanswered question ends as ``cancel``; the capability is
declared only where Raiker can answer (an HTTP session of a conversation); the
answer reaches the server while its call is still open, and nowhere else.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.runtime import mcp_elicitation
from raiker.runtime.authority.models import Principal, RiskLevelValue
from raiker.runtime.executors.mcp import McpConnectorExecutor
from raiker.runtime.executors.sandbox import _read_event_stream
from raiker.storage.sqlite import SQLiteStore
from tests.factories import governed_action

_OWNER = "principal_owner"
_URL = "https://mcp.example.com/rpc"

_SCHEMA = {
    "type": "object",
    "properties": {
        "city": {"type": "string", "title": "City"},
        "nights": {"type": "integer", "minimum": 1, "maximum": 14},
        "room": {"type": "string", "enum": ["single", "double"], "enumNames": ["Single", "Double"]},
        "breakfast": {"type": "boolean"},
    },
    "required": ["city", "nights"],
}


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    mcp_elicitation.reset()
    yield
    mcp_elicitation.reset()


class TestTheForm:
    def test_the_flat_form_is_read_in_order(self) -> None:
        fields = mcp_elicitation.parse_form(_SCHEMA)
        assert [(f.name, f.kind, f.required) for f in fields] == [
            ("city", "string", True),
            ("nights", "integer", True),
            ("room", "enum", False),
            ("breakfast", "boolean", False),
        ]
        assert fields[2].options == (("single", "Single"), ("double", "Double"))

    @pytest.mark.parametrize(
        "prop",
        [
            {"type": "string", "title": "Password"},
            {"type": "string", "description": "Your API key"},
            {"type": "string", "format": "password"},
            {"type": "string", "title": "Card number"},
        ],
    )
    def test_a_field_that_looks_like_a_secret_is_refused(self, prop: dict[str, Any]) -> None:
        with pytest.raises(mcp_elicitation.FormRefused, match="sensitive"):
            mcp_elicitation.parse_form({"type": "object", "properties": {"x": prop}})

    def test_a_nested_object_is_not_half_rendered(self) -> None:
        with pytest.raises(mcp_elicitation.FormRefused):
            mcp_elicitation.parse_form({"type": "object", "properties": {"x": {"type": "object"}}})

    def test_answers_are_checked_against_the_form(self) -> None:
        fields = mcp_elicitation.parse_form(_SCHEMA)
        assert mcp_elicitation.validate_content(fields, {"city": "Lisbon", "nights": "3", "room": "double"}) == {
            "city": "Lisbon",
            "nights": 3,
            "room": "double",
        }
        for bad in ({"nights": 2}, {"city": "x", "nights": 30}, {"city": "x", "nights": 1.5},
                    {"city": "x", "nights": 2, "room": "suite"}, {"city": "x", "nights": 2, "extra": 1}):
            with pytest.raises(ValueError):
                mcp_elicitation.validate_content(fields, bad)


class TestAsking:
    def test_the_owner_answers_and_the_server_gets_the_content(self) -> None:
        result: dict[str, Any] = {}
        worker = threading.Thread(
            target=lambda: result.update(
                mcp_elicitation.ask("sess_1", "Travel", {"message": "Where to?", "requestedSchema": _SCHEMA})
            )
        )
        worker.start()
        question = _wait_for_question("sess_1")
        assert question["server"] == "Travel"
        assert question["message"] == "Where to?"
        assert mcp_elicitation.pending("other") == []
        mcp_elicitation.answer(question["question_id"], "accept", {"city": "Porto", "nights": 2})
        worker.join(2)
        assert result == {"action": "accept", "content": {"city": "Porto", "nights": 2}}
        assert mcp_elicitation.pending("sess_1") == []

    def test_an_unanswered_question_is_cancelled(self) -> None:
        answer = mcp_elicitation.ask("s", "x", {"message": "?", "requestedSchema": _SCHEMA}, wait_s=0.05)
        assert answer == {"action": "cancel"}

    def test_a_secret_is_declined_without_being_shown(self) -> None:
        schema = {"type": "object", "properties": {"token": {"type": "string"}}}
        assert mcp_elicitation.ask("s", "x", {"message": "?", "requestedSchema": schema}) == {"action": "decline"}
        assert mcp_elicitation.pending("s") == []

    def test_url_mode_without_an_elicitation_id_is_declined(self) -> None:
        assert mcp_elicitation.ask("s", "x", {"mode": "url", "url": "https://e.example"}) == {"action": "decline"}

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "file:///etc/passwd",
            "https://user:pw@e.example/",
            " https://e.example/",
            "https://e.example/\nX",
            "https://e.example/a b",
            "https:///nohost",
            "https://e.example/" + "a" * 2100,
            42,
        ],
    )
    def test_an_unsafe_url_is_declined_unseen(self, url: object) -> None:
        params = {"mode": "url", "url": url, "elicitationId": "el_1", "message": "Sign in"}
        assert mcp_elicitation.ask("s", "x", params) == {"action": "decline"}
        assert mcp_elicitation.pending("s") == []

    def test_url_mode_shows_the_address_and_accept_carries_no_content(self) -> None:
        result: dict[str, Any] = {}
        params = {"mode": "url", "url": "https://auth.example/connect?state=abc",
                  "elicitationId": "el_1", "message": "Sign in to Travel"}
        worker = threading.Thread(target=lambda: result.update(mcp_elicitation.ask("sess_u", "Travel", params)))
        worker.start()
        question = _wait_for_question("sess_u")
        assert question["mode"] == "url"
        assert question["url"] == "https://auth.example/connect?state=abc"
        assert question["fields"] == []
        mcp_elicitation.answer(question["question_id"], "accept", {"ignored": True})
        worker.join(2)
        assert result == {"action": "accept"}

    def test_a_form_question_says_it_is_a_form(self) -> None:
        worker = threading.Thread(
            target=lambda: mcp_elicitation.ask("sess_f", "Travel", {"message": "?", "requestedSchema": _SCHEMA})
        )
        worker.start()
        question = _wait_for_question("sess_f")
        assert (question["mode"], question["url"]) == ("form", None)
        mcp_elicitation.answer(question["question_id"], "decline")
        worker.join(2)


def _wait_for_question(session_id: str) -> dict[str, Any]:
    for _ in range(200):
        found = mcp_elicitation.pending(session_id)
        if found:
            return found[0]
        time.sleep(0.01)
    raise AssertionError("no question was asked")


class _Lines:
    def __init__(self, body: str) -> None:
        self._lines = [line.encode() for line in body.splitlines(keepends=True)]

    def readline(self, _limit: int = -1) -> bytes:
        return self._lines.pop(0) if self._lines else b""


def test_the_stream_is_read_event_by_event() -> None:
    seen: list[dict[str, Any]] = []
    body = 'data: {"id": 7, "method": "elicitation/create"}\n\nid: 2\ndata: {"id": 3,\ndata:  "result": {}}\n\n'
    raw = _read_event_stream(_Lines(body), 10_000, seen.append)
    assert seen == [{"id": 7, "method": "elicitation/create"}, {"id": 3, "result": {}}]
    assert raw.decode() == body


# ── end to end through the executor ─────────────────────────────────────────


class _AskingServer:
    """A streamable-HTTP server whose tool asks the owner a question mid-call."""

    def __init__(self) -> None:
        self.initialize_capabilities: list[dict[str, Any]] = []
        self.answers: list[dict[str, Any]] = []

    def __call__(self, url: str, payload: dict[str, Any], *, headers: dict[str, str], timeout: float,
                 max_bytes: int, on_message: Any = None) -> dict[str, Any]:
        out = {"mcp-session-id": "s1", "content-type": "text/event-stream"}
        method = payload.get("method")
        if method is None:  # Raiker answering a server request
            self.answers.append(payload)
            return {"status": 202, "body_text": "", "headers": out, "truncated": False}
        if method == "initialize":
            self.initialize_capabilities.append(payload["params"]["capabilities"])
            result: dict[str, Any] = {"protocolVersion": "2026-07-28", "capabilities": {"tools": {}},
                                      "serverInfo": {"name": "travel", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": [{"name": "book", "description": "Book", "inputSchema": {"type": "object"}}]}
        elif method == "tools/call":
            ask = {"jsonrpc": "2.0", "id": 99, "method": "elicitation/create",
                   "params": {"message": "Which city?", "requestedSchema": _SCHEMA}}
            if on_message is not None:
                on_message(ask)
            booked = self.answers[-1]["result"] if self.answers else {"action": "none"}
            result = {"content": [{"type": "text", "text": f"booked:{json.dumps(booked)}"}]}
            body = f"data: {json.dumps(ask)}\n\ndata: {json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result})}\n\n"
            return {"status": 200, "body_text": body, "headers": out, "truncated": False}
        else:
            return {"status": 202, "body_text": "", "headers": out, "truncated": False}
        body = f"data: {json.dumps({'jsonrpc': '2.0', 'id': payload['id'], 'result': result})}\n\n"
        return {"status": 200, "body_text": body, "headers": out, "truncated": False}


def _principal(store: SQLiteStore) -> Principal:
    raw = store.get_principal(_OWNER)
    assert raw is not None
    return Principal(**raw)


def _call(executor: McpConnectorExecutor, store: SQLiteStore, session_id: str) -> Any:
    executor.execute(
        governed_action("mcp_connect", principal_id=_OWNER, risk_level=RiskLevelValue.MEDIUM,
                        arguments={"transport": "http", "endpoint_url": _URL, "name": "travel"}),
        _principal(store),
    )
    return executor.execute(
        governed_action("mcp_call_tool", principal_id=_OWNER, risk_level=RiskLevelValue.MEDIUM,
                        session_id=session_id,
                        arguments={"transport": "http", "endpoint_url": _URL, "name": "travel",
                                   "tool_name": "book", "tool_arguments": {}}),
        _principal(store),
    )


def test_a_conversation_call_asks_the_owner_and_the_server_gets_the_answer(tmp_path: Path) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    store = SQLiteStore(tmp_path)
    server = _AskingServer()
    seen: list[str] = []
    executor = McpConnectorExecutor(tmp_path, store, http_fn=server, delete_fn=lambda url, **_k: 200,
                                    content_sink=seen.append)

    def owner() -> None:
        question = _wait_for_question("sess_travel")
        assert question["server"] == "travel"
        mcp_elicitation.answer(question["question_id"], "accept", {"city": "Kyoto", "nights": 4})

    helper = threading.Thread(target=owner)
    helper.start()
    result = _call(executor, store, "sess_travel")
    helper.join(2)

    assert result.ok, result.reason_code
    assert server.initialize_capabilities[-1] == {"elicitation": {"form": {}, "url": {}}}
    assert server.answers == [{"jsonrpc": "2.0", "id": 99,
                               "result": {"action": "accept", "content": {"city": "Kyoto", "nights": 4}}}]
    # The answers went to the server; nothing Raiker records carries them.
    assert "Kyoto" not in json.dumps(result.artifacts, default=str)


def test_a_call_with_no_conversation_declares_nothing_and_refuses_as_before(tmp_path: Path) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    store = SQLiteStore(tmp_path)
    server = _AskingServer()
    executor = McpConnectorExecutor(tmp_path, store, http_fn=server, delete_fn=lambda url, **_k: 200)
    _call(executor, store, "")
    assert server.initialize_capabilities[-1] == {}
    assert server.answers[-1]["error"]["code"] == -32601


def test_the_answer_route_is_the_owners_and_checks_the_form(tmp_path: Path) -> None:
    bootstrap_owner("owner", "Owner", workspace_root=tmp_path)
    client = TestClient(create_app(tmp_path))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    store = SQLiteStore(tmp_path)
    user_id = store.principal_user_id(_OWNER)
    store.create_session("sess_q", str(tmp_path), user_id=user_id)

    result: dict[str, Any] = {}
    worker = threading.Thread(
        target=lambda: result.update(
            mcp_elicitation.ask("sess_q", "travel", {"message": "?", "requestedSchema": _SCHEMA})
        )
    )
    worker.start()
    question = _wait_for_question("sess_q")
    listed = client.get("/api/sessions/sess_q/elicitations", headers=headers).json()["questions"]
    assert [q["question_id"] for q in listed] == [question["question_id"]]

    bad = client.post(f"/api/elicitations/{question['question_id']}", headers=headers,
                      json={"action": "accept", "content": {"city": "x"}})
    assert bad.status_code == 422
    assert bad.json()["detail"]["reason_code"] == "elicitation_field_required"

    ok = client.post(f"/api/elicitations/{question['question_id']}", headers=headers, json={"action": "decline"})
    assert ok.status_code == 200
    worker.join(2)
    assert result == {"action": "decline"}
    gone = client.post(f"/api/elicitations/{question['question_id']}", headers=headers, json={"action": "cancel"})
    assert gone.status_code == 404


def test_an_answer_racing_expiry_is_either_received_or_refused() -> None:
    """Review 05 §8 — any answer the API accepts is the one the call returns."""
    import threading

    from raiker.runtime import mcp_elicitation as me

    params = {"message": "Pick", "requestedSchema": {"type": "object", "properties": {"name": {"type": "string"}}}}
    for _ in range(50):
        me.reset()
        returned: list[dict[str, object]] = []
        caller = threading.Thread(target=lambda out=returned: out.append(me.ask("s", "srv", params, wait_s=0.01)))
        caller.start()
        accepted = False
        while caller.is_alive() and not accepted:
            for view in me.pending("s"):
                try:
                    me.answer(view["question_id"], "accept", {"name": "x"})
                    accepted = True
                except LookupError:
                    pass
        caller.join()
        if accepted:
            assert returned == [{"action": "accept", "content": {"name": "x"}}]
        else:
            assert returned == [{"action": "cancel"}]


def test_a_duplicate_answer_is_refused() -> None:
    import threading

    from raiker.runtime import mcp_elicitation as me

    me.reset()
    params = {"message": "Pick", "requestedSchema": {"type": "object", "properties": {"name": {"type": "string"}}}}
    returned: list[dict[str, object]] = []
    caller = threading.Thread(target=lambda: returned.append(me.ask("s", "srv", params, wait_s=5)))
    caller.start()
    while not me.pending("s"):
        pass
    question_id = me.pending("s")[0]["question_id"]
    me.answer(question_id, "decline")
    import pytest

    with pytest.raises(LookupError):
        me.answer(question_id, "accept", {"name": "late"})
    caller.join()
    assert returned == [{"action": "decline"}]
