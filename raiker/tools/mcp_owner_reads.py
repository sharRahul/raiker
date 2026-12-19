"""A connected MCP server's prompts and resources, read for the owner.

Claude Code offers a server's prompt templates as slash commands
(``/mcp__server__prompt``) and its resources as ``@server:uri`` mentions. Both
are the owner putting text into their own message, never a tool the model
calls, so neither asks for approval. They follow the same rules a tool call
does otherwise: the MCP connector must not be turned off, and the server must
be connected and not paused by the monitor.

What a server returns is an outside program's text. A prompt's messages are put
in the composer for the owner to read before sending; a resource is marked as
untrusted data when it is put into a message.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from raiker.tools.mcp_tools import McpToolService

#: Bounds on what one read hands back.
MAX_ITEMS = 200
MAX_TEXT_CHARS = 100_000

_CONNECTED = "connected"
_ACTIVE = "active"


def _features(row: dict[str, Any]) -> list[str]:
    raw = row.get("server_features") or []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    return [str(item) for item in raw] if isinstance(raw, list) else []


class McpOwnerReads:
    def __init__(self, workspace_root: str | Path, store: Any, principal_id: str | None) -> None:
        self._ws = Path(workspace_root).resolve()
        self._store = store
        self._principal_id = principal_id or ""
        self._service = McpToolService(self._ws, store, principal_id=principal_id)

    def servers(self, feature: str) -> list[dict[str, Any]]:
        """Connected, unpaused servers that declared ``feature`` (prompts or resources)."""
        if not self._principal_id or not self._service.gate_enabled():
            return []
        try:
            rows = self._store.list_mcp_servers(self._principal_id)
        except Exception:  # noqa: BLE001 - a broken read offers nothing
            return []
        return [
            row
            for row in rows
            if str(row.get("status")) == _CONNECTED
            and str(row.get("monitor_state") or _ACTIVE) == _ACTIVE
            and feature in _features(row)
        ]

    def _server(self, name: str, feature: str) -> dict[str, Any] | None:
        return next((row for row in self.servers(feature) if str(row.get("name")) == name), None)

    def _read(
        self, server: dict[str, Any], operation: str, extra: dict[str, Any]
    ) -> dict[str, Any] | None:
        from raiker.contracts.ids import new_id
        from raiker.runtime.authority import GovernedAction
        from raiker.runtime.authority.models import Principal, RiskLevelValue
        from raiker.runtime.executors.mcp import McpConnectorExecutor

        raw = self._store.get_principal(self._principal_id)
        if raw is None:
            return None
        captured: list[str] = []
        executor = McpConnectorExecutor(self._ws, self._store, content_sink=captured.append)
        action = GovernedAction(
            action_id=new_id("act_"),
            principal_id=self._principal_id,
            action_type=operation,
            tool_or_service_name=operation,
            arguments={
                "server_id": str(server.get("server_id", "")),
                "name": str(server.get("name", "")),
                "command": list(server.get("command", [])),
                "transport": str(server.get("transport") or "stdio"),
                "endpoint_url": str(server.get("endpoint_url") or ""),
                "auth_ref": str(server.get("auth_ref") or ""),
                **extra,
            },
            risk_level=RiskLevelValue.LOW,
        )
        result = executor.execute(action, Principal(**raw))
        if not result.ok or not captured:
            return None
        try:
            parsed = json.loads("".join(captured))
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    # ── prompts ──────────────────────────────────────────────────────────
    def list_prompts(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for server in self.servers("prompts"):
            result = self._read(server, "mcp_list_prompts", {}) or {}
            for prompt in (result.get("prompts") or [])[:MAX_ITEMS]:
                if not isinstance(prompt, dict) or not prompt.get("name"):
                    continue
                args = [
                    {
                        "name": str(arg.get("name", ""))[:64],
                        "description": str(arg.get("description") or "")[:200],
                        "required": bool(arg.get("required")),
                    }
                    for arg in (prompt.get("arguments") or [])
                    if isinstance(arg, dict) and arg.get("name")
                ]
                out.append(
                    {
                        "server": str(server.get("name")),
                        "name": str(prompt["name"])[:128],
                        "command": f"mcp__{server.get('name')}__{prompt['name']}"[:200],
                        "description": str(prompt.get("description") or "")[:300],
                        "arguments": args,
                    }
                )
        return out

    def get_prompt(self, server_name: str, prompt: str, arguments: dict[str, str]) -> str | None:
        """The prompt's messages as one text, or None when it cannot be read."""
        server = self._server(server_name, "prompts")
        if server is None:
            return None
        result = self._read(
            server, "mcp_get_prompt", {"prompt_name": prompt, "prompt_arguments": arguments}
        )
        if result is None:
            return None
        parts: list[str] = []
        for message in result.get("messages") or []:
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, dict) and content.get("type") == "text":
                parts.append(str(content.get("text", "")))
            elif isinstance(content, dict) and content.get("type") == "resource":
                resource = content.get("resource") or {}
                if isinstance(resource, dict) and "text" in resource:
                    parts.append(str(resource["text"]))
        return "\n\n".join(parts)[:MAX_TEXT_CHARS]

    # ── resources ────────────────────────────────────────────────────────
    def list_resources(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for server in self.servers("resources"):
            result = self._read(server, "mcp_list_resources", {}) or {}
            for item in (result.get("resources") or [])[:MAX_ITEMS]:
                if not isinstance(item, dict) or not item.get("uri"):
                    continue
                uri = str(item["uri"])[:500]
                if uri.startswith("ui://"):
                    continue  # an app interface, not content for a message
                out.append(
                    {
                        "server": str(server.get("name")),
                        "uri": uri,
                        "name": str(item.get("name") or uri)[:200],
                        "description": str(item.get("description") or "")[:300],
                        "mime_type": str(item.get("mimeType") or "")[:100],
                    }
                )
        return out

    def read_resource(self, server_name: str, uri: str) -> str | None:
        """The resource's text, or None when it cannot be read or has no text."""
        server = self._server(server_name, "resources")
        if server is None:
            return None
        result = self._read(server, "mcp_read_resource", {"uri": uri})
        if result is None:
            return None
        texts = [
            str(item["text"])
            for item in result.get("contents") or []
            if isinstance(item, dict) and isinstance(item.get("text"), str)
        ]
        if not texts:
            return None
        return "\n\n".join(texts)[:MAX_TEXT_CHARS]
