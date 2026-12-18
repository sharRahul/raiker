"""``raiker mcp``: add and manage MCP servers the way Claude Code does.

The commands and the config shape follow Claude Code's ``claude mcp``:

    raiker mcp add <name> -- <command> [args...]          a local (stdio) server
    raiker mcp add --transport http <name> <url>          a remote server
    raiker mcp add -e KEY=value <name> -- <command> ...   with its environment
    raiker mcp add --transport http --header "Authorization: Bearer ${TOKEN}" <name> <url>
    raiker mcp add-json <name> '<json>'                   one server in mcpServers JSON
    raiker mcp import [path | --from claude-desktop]      every server in an mcpServers file
    raiker mcp list | get <name> | remove <name>

``import`` reads the ``{"mcpServers": {...}}`` file Claude Code keeps as a
project's ``.mcp.json`` and Claude Desktop keeps as its config, so a server
set up for Claude moves over as it is.

Where Raiker is stricter than Claude, it says so:

* Adding is done by the owner, here or in Extensions -> MCP servers. A model
  can build a server but never add one.
* An added server starts unconnected. Its tools reach the model only after the
  owner connects it and accepts each tool, in Extensions -> MCP servers, which
  is Raiker's form of the approval Claude asks for before a project's servers
  run.
* A remote server's token is never stored. It is named as ``${VAR}``, an
  environment variable read when Raiker connects, the way ``.mcp.json``
  expands it. A literal token is refused.
* A local server's ``env`` values are kept as that server's secrets in the
  vault, never on its command line.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import sys
from pathlib import Path
from typing import Any

_ENV_REF = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$")
_BEARER = re.compile(r"^\s*authorization\s*:\s*bearer\s+(.+?)\s*$", re.IGNORECASE)
_NEXT_STEP = "Next: connect it and accept its tools in Extensions -> MCP servers."


class McpConfigError(ValueError):
    """A server entry Raiker cannot add as written."""


def _token_ref(value: str) -> str:
    """The environment variable a ``${VAR}`` token names; a literal is refused."""
    match = _ENV_REF.match(value.strip())
    if match is None:
        raise McpConfigError(
            "Raiker never stores a remote server's token. Write it as ${VARIABLE} "
            "and set that variable where Raiker runs."
        )
    return match.group(1)


def _auth_ref_from_headers(headers: dict[str, str]) -> str | None:
    auth_ref: str | None = None
    for key, value in headers.items():
        if key.strip().lower() != "authorization":
            raise McpConfigError(
                f"Only an Authorization header is supported for a remote server, not {key!r}."
            )
        match = _BEARER.match(f"{key}: {value}")
        if match is None:
            raise McpConfigError("The Authorization header must be 'Bearer ${VARIABLE}'.")
        auth_ref = _token_ref(match.group(1))
    return auth_ref


def parse_server_entry(name: str, entry: Any) -> dict[str, Any]:
    """One ``mcpServers`` entry, in Claude's shape, as what Raiker will add.

    Returns ``{"transport": "stdio", "command", "args", "env"}`` or
    ``{"transport": "http", "url", "auth_ref"}``.
    """
    if not isinstance(entry, dict):
        raise McpConfigError(f"{name}: a server entry must be an object.")
    kind = str(entry.get("type") or entry.get("transport") or "").strip().lower()
    if entry.get("url") or kind in {"http", "streamable-http", "sse"}:
        url = str(entry.get("url") or "").strip()
        if not url:
            raise McpConfigError(f"{name}: a remote server needs url.")
        headers = entry.get("headers") or {}
        if not isinstance(headers, dict):
            raise McpConfigError(f"{name}: headers must be an object.")
        return {
            "transport": "http",
            "url": url,
            "auth_ref": _auth_ref_from_headers({str(k): str(v) for k, v in headers.items()}),
        }
    if kind not in {"", "stdio"}:
        raise McpConfigError(f"{name}: unknown server type {kind!r}.")
    command = str(entry.get("command") or "").strip()
    if not command:
        raise McpConfigError(f"{name}: a local server needs command.")
    args = entry.get("args") or []
    env = entry.get("env") or {}
    if not isinstance(args, list) or not isinstance(env, dict):
        raise McpConfigError(f"{name}: args must be a list and env an object.")
    return {
        "transport": "stdio",
        "command": command,
        "args": [str(part) for part in args],
        "env": {str(k): _expand(str(v)) for k, v in env.items()},
    }


def _expand(value: str) -> str:
    """``${VAR}`` and ``${VAR:-default}`` in an env value, as ``.mcp.json`` expands them."""

    def replace(match: re.Match[str]) -> str:
        name, _, default = match.group(1).partition(":-")
        found = os.environ.get(name)
        if found is None and not default:
            raise McpConfigError(f"The environment variable {name} is not set.")
        return found if found is not None else default

    return re.sub(r"\$\{([A-Za-z_][A-Za-z0-9_]*(?::-[^}]*)?)\}", replace, value)


def claude_desktop_config_path() -> Path:
    """Where Claude Desktop keeps its config on this platform."""
    system = platform.system()
    if system == "Darwin":
        return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"
    if system == "Windows":
        return (
            Path(os.environ.get("APPDATA", str(Path.home()))) / "Claude/claude_desktop_config.json"
        )
    return Path.home() / ".config/Claude/claude_desktop_config.json"


def add_server(
    workspace: Path, name: str, spec: dict[str, Any], *, principal_id: str | None = None
) -> tuple[bool, str]:
    """Add one parsed server for the owner. Returns (ok, message)."""
    from raiker.control.service import RuntimeControlService

    control = RuntimeControlService(workspace)
    if spec["transport"] == "http":
        result = control.create_remote_mcp_server(
            principal_id, name, spec["url"], spec.get("auth_ref")
        )
    else:
        result = control.create_local_mcp_server(
            principal_id, name, spec["command"], spec["args"], spec["env"]
        )
    if not result.ok:
        return False, f"{name}: not added ({result.reason_code})."
    added = (result.data or {}).get("name", name)
    return True, f"Added {spec['transport']} MCP server {added}."


def _store(workspace: Path) -> tuple[Any, str | None]:
    from raiker.cli.principal_resolver import resolve_local_principal
    from raiker.storage.sqlite import SQLiteStore

    principal, _reason = resolve_local_principal(workspace)
    return SQLiteStore(workspace), principal.principal_id if principal is not None else None


def _describe(row: dict[str, Any]) -> str:
    transport = str(row.get("transport") or "stdio")
    if transport == "http":
        where = str(row.get("endpoint_url") or "")
    else:
        command = row.get("command") or []
        if isinstance(command, str):
            try:
                command = json.loads(command)
            except ValueError:
                command = [command]
        # The program's name only: arguments can hold paths or tokens.
        program = str(command[0]).replace("\\", "/").rsplit("/", 1)[-1] if command else ""
        where = f"{program} (+{max(len(command) - 1, 0)} args)"
    tools = row.get("tools") or []
    if isinstance(tools, str):
        try:
            tools = json.loads(tools)
        except ValueError:
            tools = []
    return (
        f"{row.get('name')}  {transport}  {where}  status={row.get('status')}  tools={len(tools)}"
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="raiker mcp", description="Add and manage MCP servers.")
    parser.add_argument(
        "--workspace", default=".", help="Raiker workspace (default: current folder)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="Add a server, as `claude mcp add` does.")
    add.add_argument("--transport", "-t", choices=["stdio", "http", "sse"], default="stdio")
    add.add_argument("--env", "-e", action="append", default=[], metavar="KEY=value")
    add.add_argument("--header", "-H", action="append", default=[], metavar="'Name: value'")
    add.add_argument(
        "--scope",
        "-s",
        choices=["local", "user", "project"],
        default="local",
        help="Accepted for Claude compatibility; Raiker keeps servers per owner.",
    )
    add.add_argument("name")
    add.add_argument(
        "target",
        nargs=argparse.REMAINDER,
        help="The command and its args after --, or the URL for http.",
    )

    add_json = sub.add_parser("add-json", help="Add one server from its mcpServers JSON.")
    add_json.add_argument("name")
    add_json.add_argument("json")

    imp = sub.add_parser("import", help="Add every server in an mcpServers file.")
    imp.add_argument("path", nargs="?", help="Default: .mcp.json in the workspace.")
    imp.add_argument("--from", dest="source", choices=["claude-desktop"])

    sub.add_parser("list", help="List the owner's servers.")
    get = sub.add_parser("get", help="Show one server.")
    get.add_argument("name")
    remove = sub.add_parser("remove", help="Remove one server.")
    remove.add_argument("name")
    return parser


def _spec_from_add(args: argparse.Namespace) -> dict[str, Any]:
    target = list(args.target)
    if target[:1] == ["--"]:
        target = target[1:]
    if not target:
        raise McpConfigError("Give the command after --, or the URL for an http server.")
    if args.transport in {"http", "sse"}:
        headers: dict[str, str] = {}
        for header in args.header:
            key, sep, value = header.partition(":")
            if not sep:
                raise McpConfigError(f"A header is 'Name: value', not {header!r}.")
            headers[key.strip()] = value.strip()
        entry: dict[str, Any] = {"type": "http", "url": target[0], "headers": headers}
    else:
        env: dict[str, str] = {}
        for pair in args.env:
            key, sep, value = pair.partition("=")
            if not sep or not key:
                raise McpConfigError(f"An environment entry is KEY=value, not {pair!r}.")
            env[key] = value
        entry = {"command": target[0], "args": target[1:], "env": env}
    return parse_server_entry(args.name, entry)


def _load_servers(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise McpConfigError(f"No such file: {path}") from None
    except ValueError as exc:
        raise McpConfigError(f"{path} is not valid JSON: {exc}") from None
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        raise McpConfigError(f"{path} has no mcpServers object.")
    return servers


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    workspace = Path(args.workspace)
    try:
        if args.command == "add":
            ok, message = add_server(workspace, args.name, _spec_from_add(args))
            print(message + (f" {_NEXT_STEP}" if ok else ""))
            return 0 if ok else 1
        if args.command == "add-json":
            try:
                entry = json.loads(args.json)
            except ValueError as exc:
                raise McpConfigError(f"Not valid JSON: {exc}") from None
            ok, message = add_server(workspace, args.name, parse_server_entry(args.name, entry))
            print(message + (f" {_NEXT_STEP}" if ok else ""))
            return 0 if ok else 1
        if args.command == "import":
            path = (
                claude_desktop_config_path()
                if args.source == "claude-desktop"
                else Path(args.path)
                if args.path
                else workspace / ".mcp.json"
            )
            failures = 0
            for name, entry in _load_servers(path).items():
                try:
                    ok, message = add_server(workspace, name, parse_server_entry(name, entry))
                except McpConfigError as exc:
                    ok, message = False, f"{name}: not added ({exc})"
                failures += not ok
                print(message)
            print(_NEXT_STEP)
            return 1 if failures else 0
        store, principal_id = _store(workspace)
        if principal_id is None:
            print("No Raiker owner in this workspace yet; finish setup first.", file=sys.stderr)
            return 1
        if args.command == "list":
            rows = store.list_mcp_servers(principal_id)
            print("\n".join(_describe(row) for row in rows) if rows else "No MCP servers.")
            return 0
        from raiker.runtime.executors.mcp import _normalize_server_name

        row = store.get_mcp_server_by_name(
            principal_id, _normalize_server_name(args.name) or args.name
        )
        if row is None:
            print(f"No MCP server named {args.name}.", file=sys.stderr)
            return 1
        if args.command == "get":
            print(_describe(row))
            return 0
        from raiker.control.service import RuntimeControlService

        result = RuntimeControlService(workspace).delete_mcp_server(
            None, str(row["server_id"]), expected_name=str(row["name"])
        )
        print(f"Removed {args.name}." if result.ok else f"Not removed ({result.reason_code}).")
        return 0 if result.ok else 1
    except McpConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
