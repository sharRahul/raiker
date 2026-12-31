"""The task receipt (Quiet UI 06, QUI-F16): read from a turn's own records.

Every field comes from the audit events the runtime wrote for the turn. A call
that failed or was refused is not on the receipt, because it did not happen;
the approval time is the time the owner's decision was recorded.
"""

from __future__ import annotations

from typing import Any

from raiker.control.turn_receipt import build_turn_receipt

LOCAL = frozenset({"ollama"})


def _proposed(action_id: str, tool: str, **arguments: Any) -> dict[str, Any]:
    return {"event_type": "action_proposed", "payload": {"action": {"action_id": action_id, "tool_name": tool, "arguments": arguments}}}


def _done(action_id: str, status: str = "success") -> dict[str, Any]:
    return {"event_type": "tool_completed", "payload": {"action_id": action_id, "status": status, "output": {"status": status}}}


def _model(provider: str = "anthropic", model: str = "claude-haiku-4-5", **usage: int) -> list[dict[str, Any]]:
    return [
        {"event_type": "model_request_started", "payload": {"model": model, "provider": provider}},
        {"event_type": "model_request_completed", "payload": {"usage": usage}},
    ]


def test_a_read_only_turn_counts_its_reads_and_sends_nothing_else() -> None:
    events = [
        *_model(input_tokens=300, output_tokens=60),
        _proposed("a1", "read_file", path="notes.txt"), _done("a1"),
        _proposed("a2", "read_file", path="plan.md"), _done("a2"),
        *_model(input_tokens=400, output_tokens=50, cache_read_tokens=8000),
    ]
    receipt = build_turn_receipt("turn_1", events, local_providers=LOCAL)
    assert receipt["model"] == "claude-haiku-4-5"
    assert receipt["local"] is False
    assert receipt["reads"] == {"file": 2}
    assert receipt["changes"] == []
    assert receipt["left_computer"] == []
    assert receipt["_usage"] == {"input_tokens": 700, "output_tokens": 110, "cache_read_tokens": 8000, "cache_write_tokens": 0}


def test_a_change_carries_its_approval_time_and_a_failure_is_not_listed() -> None:
    events = [
        *_model(),
        _proposed("w1", "write_file", path="reply.md"),
        {"event_type": "approval_received", "timestamp": "2026-10-24T10:41:00Z", "payload": {"action_id": "w1"}},
        {"event_type": "approval_executed", "payload": {"action_id": "w1", "status": "success"}},
        _proposed("w2", "write_file", path="other.md"), _done("w2", "failed"),
        _proposed("s1", "web_search", query="flights"), _done("s1"),
    ]
    receipt = build_turn_receipt("turn_2", events, local_providers=LOCAL)
    assert receipt["changes"] == [{"label": "Write file", "approved_at": "2026-10-24T10:41:00Z"}]
    assert receipt["reads"] == {"web page": 1}
    assert receipt["left_computer"] == ["the web"]


def test_a_local_model_is_said_to_be_local_and_bookkeeping_is_not_a_read() -> None:
    events = [*_model(provider="ollama", model="llama3"), _proposed("p1", "update_plan"), _done("p1")]
    receipt = build_turn_receipt("turn_3", events, local_providers=LOCAL)
    assert receipt["local"] is True
    assert receipt["reads"] == {}


def test_a_local_runtimes_cloud_model_is_not_said_to_be_local() -> None:
    """Found 2026-11-07: `gpt-oss:20b-cloud` was receipted *nothing left this computer*."""
    for model in ("gpt-oss:20b-cloud", "deepseek-v4-pro:cloud"):
        receipt = build_turn_receipt("turn_c", _model(provider="ollama", model=model), local_providers=LOCAL)
        assert receipt["local"] is False


def test_a_connector_read_names_its_service() -> None:
    events = [*_model(), _proposed("g1", "outlook_read", resource="message"), _done("g1")]
    receipt = build_turn_receipt("turn_4", events, local_providers=LOCAL)
    assert receipt["reads"] == {"message": 1}
    assert receipt["left_computer"] == ["Outlook"]


def test_a_task_receipt_sums_its_own_conversation(tmp_path: Any, monkeypatch: Any) -> None:
    """A routine's receipt adds up its turns; one unpriced billable turn makes the cost unknown."""
    from fastapi.testclient import TestClient

    from raiker.api.app import create_app
    from raiker.control.dashboard import DashboardService
    from raiker.storage.sqlite import SQLiteStore

    client = TestClient(create_app(tmp_path))
    token = client.post("/api/auth/register", json={"username": "owner", "password": "a-long-password-1"}).json()["token"]
    h = {"Authorization": f"Bearer {token}"}
    store = SQLiteStore(tmp_path)
    principal = client.get("/api/auth/whoami", headers=h).json()["principal_id"]
    user_id = store.principal_user_id(principal)
    from raiker.contracts.models import TaskRecord

    store.create_session("sess_run", str(tmp_path), title="Morning brief", user_id=user_id)
    store.insert_task(TaskRecord(
        task_id="task_brief", session_id="sess_run", title="Morning brief", objective="Brief me.",
        status="completed", created_at="2026-10-26T00:00:00Z", updated_at="2026-10-26T00:00:00Z",
        thread_session_id="sess_run",
    ))
    for turn_id in ("turn_a", "turn_b"):
        store.insert_turn("sess_run", turn_id, "Brief me.")
        store.complete_turn(turn_id, "completed", "Done.")
    receipts = {
        "turn_a": {"model": "claude-haiku-4-5", "local": False, "reads": {"web page": 2}, "changes": [],
                   "left_computer": ["the web"], "cost_usd": 0.01, "cost_basis": "priced", "duration_ms": 4000},
        "turn_b": {"model": "claude-haiku-4-5", "local": False, "reads": {"web page": 1, "file": 1},
                   "changes": [{"label": "Send email", "approved_at": "2026-10-26T08:00:00Z"}],
                   "left_computer": ["Gmail", "the web"], "cost_usd": 0.02, "cost_basis": "priced", "duration_ms": None},
    }
    monkeypatch.setattr(
        DashboardService, "turn_receipt",
        lambda _self, _session, turn_id, *, timing, **_kw: (
            timing.append((100, 2000)), {"turn_id": turn_id, **receipts[turn_id]}
        )[1],
    )
    answer = client.get("/api/tasks/task_brief/receipt", headers=h)
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["turns"] == 2
    assert body["duration_ms"] == 4000
    assert body["tokens_per_second"] == 50.0
    assert body["models"] == ["claude-haiku-4-5"]
    assert body["reads"] == {"web page": 3, "file": 1}
    assert body["changes"] == [{"label": "Send email", "approved_at": "2026-10-26T08:00:00Z"}]
    assert sorted(body["left_computer"]) == ["Gmail", "the web"]
    assert body["cost_basis"] == "priced"
    assert abs(body["cost_usd"] - 0.03) < 1e-9
    receipts["turn_b"]["cost_basis"] = "unknown"
    receipts["turn_b"]["cost_usd"] = None
    assert client.get("/api/tasks/task_brief/receipt", headers=h).json()["cost_basis"] == "unknown"
    assert client.get("/api/tasks/task_nope/receipt", headers=h).status_code == 404


def test_a_fallback_answer_names_the_candidate_it_replaced_and_why() -> None:
    """MD-5 — "Answered by llama3 because Anthropic was rate-limited"."""
    from raiker.control.turn_receipt import build_turn_receipt

    events = [
        {"event_type": "model_request_started", "payload": {"provider": "anthropic", "model": "claude"}},
        {"event_type": "model_fallback_engaged", "payload": {
            "provider": "ollama", "model": "llama3", "fallback_rank": 1,
            "after_provider": "anthropic", "after_reason": "provider_rate_limited",
        }},
        {"event_type": "model_request_started", "payload": {"provider": "ollama", "model": "llama3"}},
    ]
    receipt = build_turn_receipt("t", events, local_providers=frozenset({"ollama"}))
    assert receipt["model"] == "llama3"
    assert receipt["fallback"] == {"after_provider": "anthropic", "reason": "provider_rate_limited"}
    plain = build_turn_receipt("t", events[:1], local_providers=frozenset())
    assert plain["fallback"] is None


def test_speed_counts_only_streamed_and_timed_requests() -> None:
    timed = {"event_type": "model_request_completed", "payload": {"usage": {"output_tokens": 200}, "generation_ms": 4000}}
    untimed = {"event_type": "model_request_completed", "payload": {"usage": {"output_tokens": 900}}}
    events = [{"event_type": "model_request_started", "payload": {"model": "llama3", "provider": "ollama"}}, timed, untimed]
    receipt = build_turn_receipt("turn_s", events, local_providers=LOCAL)
    assert receipt["output_tokens"] == 1100
    assert receipt["tokens_per_second"] == 50.0


def test_no_speed_without_a_long_enough_timed_request() -> None:
    brief = {"event_type": "model_request_completed", "payload": {"usage": {"output_tokens": 3}, "generation_ms": 40}}
    assert build_turn_receipt("turn_b", [brief], local_providers=LOCAL)["tokens_per_second"] is None
    assert build_turn_receipt("turn_n", _model(output_tokens=10), local_providers=LOCAL)["tokens_per_second"] is None


def test_time_taken_adds_requests_and_stops_and_is_none_when_untimed() -> None:
    whole = {"event_type": "model_request_completed", "payload": {"elapsed_ms": 5000, "generation_ms": 4000}}
    older = {"event_type": "model_request_completed", "payload": {"first_output_ms": 700, "generation_ms": 300}}
    stopped = {"event_type": "model_request_stopped", "payload": {"elapsed_ms": 1200}}
    assert build_turn_receipt("t", [whole, older, stopped], local_providers=LOCAL)["duration_ms"] == 7200
    assert build_turn_receipt("t", _model(output_tokens=9), local_providers=LOCAL)["duration_ms"] is None


def test_time_taken_leaves_out_waiting_for_a_decision() -> None:
    asked = {"event_type": "model_request_completed", "payload": {"elapsed_ms": 1000}}
    events = [
        _at(1, asked), _at(1, _proposed("w1", "write_file", path="a.md")),
        _at(50, {"event_type": "approval_received", "payload": {"action_id": "w1"}}),
        _at(50, {"event_type": "tool_started", "payload": {"action_id": "w1"}}),
        _at(52, _done("w1")), _at(53, asked),
    ]
    assert build_turn_receipt("t", events, local_providers=LOCAL)["duration_ms"] == 4000


def _at(second: float, event: dict[str, Any]) -> dict[str, Any]:
    return {**event, "timestamp": f"2026-12-29T10:00:{second:06.3f}Z"}


def _failed(action_id: str, reason: str, status: str = "failed") -> dict[str, Any]:
    return {"event_type": "tool_failed", "payload": {"action_id": action_id, "status": status, "error": {"type": reason}}}


def test_time_is_split_so_a_slow_model_and_a_failing_read_look_different() -> None:
    started = {"event_type": "tool_started", "payload": {"action_id": "r1"}}
    events = [
        {"event_type": "model_request_completed", "payload": {
            "model_load_ms": 4000, "prompt_ms": 9000, "first_output_ms": 13_500, "generation_ms": 2000}},
        _at(1, _proposed("r1", "read_file", path="app/README.md")),
        _at(1, started),
        _at(1.25, {"event_type": "tool_completed", "payload": {
            "action_id": "r1", "status": "success", "output": {"status": "success", "path": "app/README.md"}}}),
    ]
    receipt = build_turn_receipt("turn_s", events, local_providers=LOCAL)
    assert receipt["stages"] == [
        {"stage": "model_load", "ms": 4000, "reported": True},
        {"stage": "prompt", "ms": 9000, "reported": True},
        {"stage": "waiting", "ms": 500, "reported": False},
        {"stage": "file_read", "ms": 250, "reported": False},
        {"stage": "writing", "ms": 2000, "reported": False},
    ]
    assert receipt["files"] == ["app/README.md"]


def test_a_provider_that_times_nothing_is_not_given_invented_stages() -> None:
    events = [{"event_type": "model_request_completed", "payload": {"first_output_ms": 800, "generation_ms": 100}}]
    receipt = build_turn_receipt("turn_w", events, local_providers=LOCAL)
    assert [row["stage"] for row in receipt["stages"]] == ["waiting", "writing"]


def test_a_failed_read_stays_failed_and_is_counted() -> None:
    """A result with a valid shape is still a failure when its status says so."""
    events = [
        _proposed("r1", "read_file", path="READM.md"), _failed("r1", "not_found"),
        _proposed("r2", "read_file", path="READM.md"),
        {"event_type": "tool_completed", "payload": {
            "action_id": "r2", "status": "failed", "output": {"status": "failed", "error": {"type": "not_found"}}}},
        _proposed("r3", "read_file", path=".env"), _failed("r3", "protected_path", "denied"),
    ]
    receipt = build_turn_receipt("turn_f", events, local_providers=LOCAL)
    assert receipt["reads"] == {}
    assert receipt["files"] == []
    assert receipt["failed_reads"] == [
        {"path": "READM.md", "reason": "not_found", "times": 2, "suggestions": []},
        {"path": ".env", "reason": "denied", "times": 1, "suggestions": []},
    ]
