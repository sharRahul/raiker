"""`run_command` is offered only where a command grant exists (regular use, 2026-11-16)."""

from __future__ import annotations

from pathlib import Path

from raiker.models.contracts import ModelResponse, ToolCallProposal
from raiker.models.tool_call_validation import validate_tool_call
from tests.test_turn_resume_after_approval import ScriptedRouter, _envelope, _orchestrator


def _offered(tmp_path: Path, granted: bool, window: int | None = None) -> set[str]:
    router = ScriptedRouter([ModelResponse(text="ok")])
    orchestrator = _orchestrator(tmp_path, router)
    envelope = _envelope("Run the tests")
    if granted:
        store = orchestrator.tool_broker.store
        assert store is not None
        store.put_session_command_grant(
            session_id=envelope.session_id, principal_id="principal_owner",
            commands=[["python3", "-m", "unittest"]], timeout_seconds=60,
            expires_at="2999-01-01T00:00:00+00:00",
        )
    orchestrator._preselect_turn_tools(envelope)
    if window is not None:
        orchestrator._context_window_tokens = lambda *_: window  # type: ignore[method-assign, assignment]
        return {spec.name for spec in orchestrator._turn_tool_specs("ollama", "small")}
    return {spec.name for spec in orchestrator._turn_tool_specs()}


def test_without_a_grant_the_model_is_not_offered_run_command(tmp_path: Path) -> None:
    offered = _offered(tmp_path, granted=False)
    assert "run_command" not in offered
    assert "shell" in offered


def test_with_a_grant_run_command_is_offered(tmp_path: Path) -> None:
    assert "run_command" in _offered(tmp_path, granted=True)


def test_a_small_window_still_carries_the_granted_command_tool(tmp_path: Path) -> None:
    """Without it, a request for a background run left only the tool that checks on one."""
    assert "run_command" in _offered(tmp_path / "granted", granted=True, window=8192)
    assert "run_command" not in _offered(tmp_path / "plain", granted=False, window=8192)


def test_background_said_in_words_reaches_the_shell_tool_as_a_yes_or_no() -> None:
    def asked(value: object) -> object:
        proposal = ToolCallProposal("call_1", "shell", {"command": "npm run dev", "background": value})
        return validate_tool_call(proposal).arguments["background"]

    assert asked("true") is True and asked("False") is False and asked(True) is True
