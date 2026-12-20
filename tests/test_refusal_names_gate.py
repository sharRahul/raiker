"""B4 — a call refused because its switch is off names that switch."""

from __future__ import annotations

from typing import Any

from raiker.contracts.models import ToolAction
from raiker.contracts.streaming import StreamEvent
from raiker.runtime.orchestrator import RuntimeOrchestrator


def _refuse(reasons: list[str]) -> dict[str, Any]:
    orchestrator = object.__new__(RuntimeOrchestrator)
    sink: list[StreamEvent] = []
    orchestrator._sink = sink
    action = ToolAction(
        action_id="act_1",
        tool_name="write_file",
        arguments={"path": "notes.txt"},
        risk_level="medium",
        requires_approval=True,
    )
    orchestrator._stream_tool_refusal(action, reasons)
    payload: dict[str, Any] = sink[-1].payload
    return payload


def test_switched_off_refusal_names_the_capability() -> None:
    payload = _refuse(["disabled_by_capability_gate"])
    assert payload["capability"] == "file_write_execution"
    assert payload["status"] == "refused"


def test_other_refusals_name_no_capability() -> None:
    assert "capability" not in _refuse(["protected_path"])
