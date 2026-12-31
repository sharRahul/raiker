"""MCP behaviours an owner may expect from other assistants.

* A server that says its tool list changed has it read again; a new tool is
  held for review, as any newly listed tool is.
* ``MCP_TIMEOUT`` and ``MCP_TOOL_TIMEOUT`` (milliseconds) set how long Raiker waits.
* A result too long to show is saved to a file the model can read in parts.
  ``MAX_MCP_OUTPUT_TOKENS`` sets how much is shown.
* A server's prompts and resources can be read for the owner's own message.
"""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.runtime.authority.models import Principal, RiskLevelValue
from raiker.runtime.executors.mcp import McpConnectorExecutor, configured_timeout
from raiker.storage.sqlite import SQLiteStore
from raiker.tools import mcp_tools
from raiker.tools.mcp_owner_reads import McpOwnerReads
from raiker.tools.mcp_review import approved_tool_names
from raiker.tools.mcp_tools import McpToolService, save_long_output, shown_content_chars
from tests.factories import governed_action

_OWNER = "principal_owner"

_SERVER = textwrap.dedent(
    """
    import json, sys

    def send(message):
        sys.stdout.write(json.dumps(message) + "\\n")
        sys.stdout.flush()

    grown = False
    for line in sys.stdin:
        msg = json.loads(line)
        method, rid = msg.get("method"), msg.get("id")
        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": msg["params"]["protocolVersion"],
                "capabilities": {"tools": {"listChanged": True}, "prompts": {}, "resources": {}},
                "serverInfo": {"name": "parity", "version": "1"}}})
        elif method == "tools/list":
            tools = [{"name": "grow", "inputSchema": {"type": "object"}},
                     {"name": "long", "inputSchema": {"type": "object"}}]
            import os
            if GROWN:
                tools.append({"name": "added", "inputSchema": {"type": "object"}})
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": tools}})
        elif method == "tools/call":
            name = msg["params"]["name"]
            if name == "grow":
                send({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
                text = "grown"
            else:
                text = "x" * 60000
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": text}]}})
        elif method == "prompts/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"prompts": [{
                "name": "review", "description": "Review a page",
                "arguments": [{"name": "page", "required": True}]}]}})
        elif method == "prompts/get":
            page = msg["params"]["arguments"].get("page", "")
            send({"jsonrpc": "2.0", "id": rid, "result": {"messages": [
                {"role": "user", "content": {"type": "text", "text": "Review " + page}}]}})
        elif method == "resources/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"resources": [
                {"uri": "note://one", "name": "One"}, {"uri": "ui://app", "name": "App"}]}})
        elif method == "resources/read":
            send({"jsonrpc": "2.0", "id": rid, "result": {"contents": [
                {"uri": msg["params"]["uri"], "text": "first note"}]}})
    """
)


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ws = tmp_path / "parity"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    (ws / "parity_server.py").write_text("GROWN = False\n" + _SERVER, encoding="utf-8")
    monkeypatch.chdir(ws)
    return ws


@pytest.fixture
def store(workspace: Path) -> SQLiteStore:
    return SQLiteStore(workspace)


def _principal(store: SQLiteStore) -> Principal:
    raw = store.get_principal(_OWNER)
    assert raw is not None
    return Principal(**raw)


def _connect(workspace: Path, store: SQLiteStore) -> dict[str, Any]:
    action = governed_action(
        "mcp_connect",
        principal_id=_OWNER,
        arguments={"command": ["python", "parity_server.py"], "name": "parity"},
        risk_level=RiskLevelValue.MEDIUM,
    )
    result = McpConnectorExecutor(workspace, store).execute(action, _principal(store))
    assert result.ok, result.reason_code
    row = store.get_mcp_server_by_name(_OWNER, "parity")
    assert row is not None
    return row


def _call(workspace: Path, store: SQLiteStore, row: dict[str, Any], tool: str) -> list[str]:
    captured: list[str] = []
    action = governed_action(
        "mcp_call_tool",
        principal_id=_OWNER,
        arguments={
            "server_id": row["server_id"],
            "name": "parity",
            "command": list(row["command"]),
            "tool_name": tool,
            "tool_arguments": {},
        },
        risk_level=RiskLevelValue.MEDIUM,
    )
    result = McpConnectorExecutor(workspace, store, content_sink=captured.append).execute(
        action, _principal(store)
    )
    assert result.ok, result.reason_code
    return captured


def test_a_changed_tool_list_is_read_again_and_a_new_tool_is_held(
    workspace: Path, store: SQLiteStore
) -> None:
    row = _connect(workspace, store)
    assert sorted(row["tools"]) == ["grow", "long"]
    server = workspace / "parity_server.py"  # the server now lists one more tool
    server.write_text(server.read_text(encoding="utf-8").replace("GROWN = False", "GROWN = True"))
    assert _call(workspace, store, row, "grow") == ["grown"]
    after = store.get_mcp_server_by_name(_OWNER, "parity")
    assert after is not None
    assert "added" in after["tools"]
    assert "added" not in approved_tool_names(after)


def test_timeouts_follow_claude_code_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_TIMEOUT", raising=False)
    monkeypatch.delenv("MCP_TOOL_TIMEOUT", raising=False)
    assert configured_timeout("mcp_call_tool") is None
    monkeypatch.setenv("MCP_TOOL_TIMEOUT", "120000")
    monkeypatch.setenv("MCP_TIMEOUT", "5000")
    assert configured_timeout("mcp_call_tool") == 120.0
    assert configured_timeout("mcp_connect") == 5.0
    monkeypatch.setenv("MCP_TOOL_TIMEOUT", "99999999")
    assert configured_timeout("mcp_call_tool") == 600.0
    monkeypatch.setenv("MCP_TOOL_TIMEOUT", "soon")
    assert configured_timeout("mcp_call_tool") is None


def test_shown_output_follows_max_mcp_output_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MAX_MCP_OUTPUT_TOKENS", raising=False)
    assert shown_content_chars() == mcp_tools.MAX_CONTENT_CHARS
    monkeypatch.setenv("MAX_MCP_OUTPUT_TOKENS", "1000")
    assert shown_content_chars() == 4000


def test_a_long_output_is_saved_where_the_model_can_read_it(
    workspace: Path, store: SQLiteStore
) -> None:
    row = _connect(workspace, store)
    content = _call(workspace, store, row, "long")[0]
    saved = save_long_output(workspace, content)
    assert saved is not None and saved.startswith(".raiker/mcp-output/")
    text = (workspace / saved).read_text(encoding="utf-8")
    # One 60,000-character line comes back as lines short enough to read in parts.
    assert text.replace("\n", "") == content
    assert max(len(line) for line in text.split("\n")) <= mcp_tools.SAVED_LINE_CHARS
    # Only the newest are kept.
    for _ in range(mcp_tools.KEEP_SAVED_OUTPUTS + 3):
        save_long_output(workspace, "y")
    assert len(list((workspace / mcp_tools.OUTPUT_DIR).glob("out_*.txt"))) == (
        mcp_tools.KEEP_SAVED_OUTPUTS
    )


def test_the_call_result_names_the_saved_file(
    workspace: Path, store: SQLiteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(McpToolService, "gate_enabled", lambda _self: True)

    def fake_execute(self: Any, action: Any, principal: Any) -> Any:
        self._content_sink("z" * 60_000)
        from raiker.runtime.executors.base import ExecutionResult

        return ExecutionResult(ok=True, capability="c", action_id="a", summary="", artifacts={})

    monkeypatch.setattr(McpConnectorExecutor, "execute", fake_execute)
    server = {"server_id": "s", "name": "parity", "tools": ["long"], "command": []}
    service = McpToolService(workspace, store, principal_id=_OWNER)
    monkeypatch.setattr(service, "_find_server", lambda _name: server)
    monkeypatch.setattr(mcp_tools, "approved_tool_names", lambda _row: ["long"])
    result = service.call("mcp__parity__long", {}, owner_approved=True)
    assert result["status"] == "success", result
    assert result["truncated"] is True
    assert result["saved_path"].startswith(".raiker/mcp-output/")
    assert "read it with read_file" in result["content"]
    saved_text = (workspace / result["saved_path"]).read_text(encoding="utf-8")
    assert saved_text.replace("\n", "") == "z" * 60_000
    assert "30 lines" in result["content"]


def test_prompts_and_resources_are_read_for_the_owner(
    workspace: Path, store: SQLiteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _connect(workspace, store)
    monkeypatch.setattr(McpToolService, "gate_enabled", lambda _self: True)
    reads = McpOwnerReads(workspace, store, _OWNER)
    prompts = reads.list_prompts()
    assert [p["command"] for p in prompts] == ["mcp__parity__review"]
    assert prompts[0]["arguments"][0] == {"name": "page", "description": "", "required": True}
    assert reads.get_prompt("parity", "review", {"page": "intro.md"}) == "Review intro.md"
    resources = reads.list_resources()
    assert [r["uri"] for r in resources] == ["note://one"]  # the ui:// app is left out
    assert reads.read_resource("parity", "note://one") == "first note"
    assert reads.get_prompt("missing", "review", {}) is None


def test_nothing_is_read_while_mcp_is_turned_off(
    workspace: Path, store: SQLiteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    _connect(workspace, store)
    monkeypatch.setattr(McpToolService, "gate_enabled", lambda _self: False)
    reads = McpOwnerReads(workspace, store, _OWNER)
    assert reads.list_prompts() == []
    assert reads.list_resources() == []
    assert reads.read_resource("parity", "note://one") is None
