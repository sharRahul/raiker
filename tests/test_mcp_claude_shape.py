"""MCP tools reach the model the way Claude offers them: the server's schema is the input schema."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from raiker.tools.broker import ToolBroker
from raiker.tools.mcp_schema import sanitize_declaration
from raiker.tools.mcp_tools import _projected_spec


def _declared(schema: dict[str, Any]) -> Any:
    return sanitize_declaration(
        {"name": "search", "description": "Search docs.", "inputSchema": schema}
    )


def test_declared_arguments_are_top_level() -> None:
    schema = {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "What to find."}},
        "required": ["query"],
    }
    spec = _projected_spec("docs", "search", _declared(schema))
    assert spec.parameters["properties"] == schema["properties"]
    assert spec.parameters["required"] == ["query"]
    assert (
        spec.to_claude_tool()["input_schema"]["properties"]["query"]["description"]
        == "What to find."
    )


def test_a_server_that_declared_nothing_gets_an_open_object() -> None:
    spec = _projected_spec("docs", "search", None)
    assert spec.parameters == {"type": "object", "properties": {}, "additionalProperties": True}


def test_the_broker_passes_arguments_through_and_unwraps_an_old_call(monkeypatch: Any) -> None:
    seen: list[dict[str, Any]] = []
    def fake_call(root: object, name: str, arguments: dict[str, Any], **kw: object) -> dict[str, Any]:
        seen.append(arguments)
        return {}

    monkeypatch.setattr("raiker.tools.broker.mcp_call", fake_call)
    broker = SimpleNamespace(
        workspace_root=".", store=None, principal_id=None, _mcp_owner_approved=set()
    )
    for args in ({"query": "x"}, {"arguments": {"query": "x"}}):
        ToolBroker._mcp_call(broker, SimpleNamespace(action_id="a", tool_name="mcp__docs__search", arguments=args))  # type: ignore[arg-type]
    assert seen == [{"query": "x"}, {"query": "x"}]
