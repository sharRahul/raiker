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
import contextlib
import json
import os
import platform
import re
import sys
from pathlib import Path
from typing import Any

_NEXT_STEP = "Next: connect it and accept its tools in Extensions -> MCP servers."


class McpConfigError(ValueError):
    """A server entry Raiker cannot add as written."""


def _checked_headers(name: str, headers: dict[str, str]) -> dict[str, str]:
    """Headers as written; ``${VAR}`` stays a reference, a literal is stored encrypted."""
    from raiker.runtime.mcp_remote_auth import validate_header

    for key, value in headers.items():
        refused = validate_header(key, value)
        if refused:
            raise McpConfigError(f"{name}: header {key!r} refused ({refused}).")
    return headers


def parse_server_entry(name: str, entry: Any) -> dict[str, Any]:
    """One ``mcpServers`` entry, in Claude's shape, as what Raiker will add.

    Returns ``{"transport": "stdio", "command", "args", "env"}`` or
    ``{"transport": "http", "url", "auth_ref", "headers"}``.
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
            "auth_ref": None,
            "headers": _checked_headers(
                name, {str(k).strip(): str(v).strip() for k, v in headers.items()}
            ),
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
    server_id = str((result.data or {}).get("server_id") or "")
    for header, value in (spec.get("headers") or {}).items():
        set_result = control.set_mcp_remote_header(principal_id, server_id, header, value)
        if not set_result.ok:
            # Nothing half-added: a server without the header it needs would only fail later.
            control.delete_mcp_server(principal_id, server_id, expected_name=str(added))
            return False, f"{name}: not added (header {header}: {set_result.reason_code})."
    if spec["transport"] == "http" and not spec.get("headers"):
        return True, (
            f"Added http MCP server {added}. If it asks you to sign in, run "
            f"`raiker mcp login {added}`."
        )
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


def user_config_path() -> Path:
    """The owner's servers for every workspace, as Claude Code's user scope."""
    from raiker.app.launcher import default_workspace

    return default_workspace() / "mcp.json"


def scope_path(workspace: Path, scope: str) -> Path | None:
    """The file a scope writes to: project is the shared ``.mcp.json``, user is the
    owner's own file, local is this workspace's store alone."""
    if scope == "project":
        return workspace / ".mcp.json"
    if scope == "user":
        return user_config_path()
    return None


def _entry_for_file(spec: dict[str, Any], raw: dict[str, Any], scope: str) -> dict[str, Any]:
    if scope == "project":
        # A project file is shared with everyone who has the repository.
        for key, value in (raw.get("headers") or {}).items():
            if "${" not in str(value):
                raise McpConfigError(
                    f"A project-scoped server is shared; write header {key} as ${{VARIABLE}}."
                )
    return raw


def write_scoped(path: Path, name: str, entry: dict[str, Any]) -> None:
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise McpConfigError(f"{path} is not valid JSON: {exc}") from None
    if not isinstance(data, dict):
        raise McpConfigError(f"{path} is not a JSON object.")
    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        raise McpConfigError(f"{path} has an mcpServers value that is not an object.")
    servers[name] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    if path.name == "mcp.json":
        with contextlib.suppress(OSError):
            path.chmod(0o600)


def drop_scoped(path: Path, name: str) -> bool:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return False
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict) or name not in servers:
        return False
    del servers[name]
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return True


def scopes_of(workspace: Path, name: str) -> list[str]:
    found = []
    for scope in ("project", "user"):
        path = scope_path(workspace, scope)
        try:
            servers = _load_servers(path) if path else {}
        except McpConfigError:
            servers = {}
        if name in servers:
            found.append(scope)
    return found or ["local"]


def login(workspace: Path, name: str, *, client_id: str | None, open_browser: bool) -> int:
    """Sign in to a remote server in the browser, as Claude Code's ``/mcp`` does: a
    one-time listener on the loopback address takes the browser's return."""
    import http.server
    import threading
    import urllib.parse
    import webbrowser

    from raiker.runtime import mcp_remote_auth
    from raiker.runtime.executors.mcp import _normalize_server_name

    store, principal_id = _store(workspace)
    if principal_id is None:
        print("No Raiker owner in this workspace yet; finish setup first.", file=sys.stderr)
        return 1
    row = store.get_mcp_server_by_name(principal_id, _normalize_server_name(name) or name)
    if row is None:
        print(f"No MCP server named {name}.", file=sys.stderr)
        return 1
    outcome: dict[str, str] = {}
    done = threading.Event()

    class Callback(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the stdlib's name
            parts = urllib.parse.urlsplit(self.path)
            if parts.path != "/api/mcp-oauth/callback":
                self.send_response(404)
                self.end_headers()
                return
            query = dict(urllib.parse.parse_qsl(parts.query))
            try:
                mcp_remote_auth.complete(
                    store, query.get("state", ""), query.get("code"), query.get("error")
                )
                outcome["ok"] = "1"
                text = "Signed in. You can close this tab and go back to the terminal."
            except mcp_remote_auth.RemoteAuthError as exc:
                outcome["reason"] = exc.reason
                text = f"Sign-in did not finish ({exc.reason})."
            body = f"<!doctype html><title>Raiker</title><p>{text}</p>".encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            done.set()

        def log_message(self, *_args: Any) -> None:
            return

    server = http.server.HTTPServer(("127.0.0.1", 0), Callback)
    serving = False
    try:
        base_url = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            url = mcp_remote_auth.start(
                store, principal_id, dict(row), base_url, client_id=client_id
            )
        except mcp_remote_auth.RemoteAuthError as exc:
            print(f"Cannot sign in to {name} ({exc.reason}).", file=sys.stderr)
            return 1
        threading.Thread(target=server.serve_forever, daemon=True).start()
        serving = True
        print(f"Open this address to sign in to {name}:\n{url}")
        if open_browser:
            webbrowser.open(url)
        if not done.wait(mcp_remote_auth.ATTEMPT_SECONDS):
            print("Sign-in timed out.", file=sys.stderr)
            return 1
    finally:
        if serving:
            server.shutdown()
        server.server_close()
    if outcome.get("ok"):
        print(f"Signed in to {name}. {_NEXT_STEP}")
        return 0
    print(f"Sign-in did not finish ({outcome.get('reason')}).", file=sys.stderr)
    return 1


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
        help=(
            "local: this workspace only. project: also written to the workspace's "
            ".mcp.json, to share with the repository. user: also written to your own "
            "mcp.json, for `raiker mcp import --from user` in other workspaces."
        ),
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
    imp.add_argument("--from", dest="source", choices=["claude-desktop", "user"])

    sub.add_parser("directory", help="List the official connectors Raiker can add in one step.")
    install = sub.add_parser(
        "install",
        help="Add a connector from the directory and sign in to it, as Claude's Connect does.",
    )
    install.add_argument("id")
    install.add_argument("--no-login", action="store_true", help="Add it without signing in.")
    install.add_argument(
        "--no-browser", action="store_true", help="Print the sign-in address only."
    )

    log_in = sub.add_parser("login", help="Sign in to a remote server in the browser.")
    log_in.add_argument("name")
    log_in.add_argument("--client-id", help="A client the server's owner gave you.")
    log_in.add_argument("--no-browser", action="store_true", help="Print the address only.")
    log_out = sub.add_parser("logout", help="Forget the sign-in for a remote server.")
    log_out.add_argument("name")

    sub.add_parser("list", help="List the owner's servers.")
    get = sub.add_parser("get", help="Show one server.")
    get.add_argument("name")
    remove = sub.add_parser("remove", help="Remove one server.")
    remove.add_argument("name")
    remove.add_argument("--scope", "-s", choices=["local", "user", "project"])
    return parser


def _spec_from_add(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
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
    return parse_server_entry(args.name, entry), entry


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
            spec, raw = _spec_from_add(args)
            path = scope_path(workspace, args.scope)
            entry = _entry_for_file(spec, raw, args.scope) if path else None
            ok, message = add_server(workspace, args.name, spec)
            if ok and path and entry is not None:
                write_scoped(path, args.name, entry)
                message += f" Saved to {path} ({args.scope} scope)."
            print(message + (f" {_NEXT_STEP}" if ok else ""))
            return 0 if ok else 1
        if args.command == "directory":
            from raiker.runtime.mcp_directory import directory

            for item in directory():
                print(
                    f"{item['id']:<14} {item['category']:<14} {item['name']} — {item['description']}"
                )
            print("Add one with: raiker mcp install <id>")
            return 0
        if args.command == "install":
            from raiker.runtime.mcp_directory import entry as directory_entry

            found = directory_entry(args.id)
            if found is None:
                raise McpConfigError(f"No connector {args.id!r}. See `raiker mcp directory`.")
            headers = (
                {found["header"]: found["header_value"]} if found["sign_in"] == "token" else {}
            )
            spec = {"transport": "http", "url": found["url"], "auth_ref": None, "headers": headers}
            ok, message = add_server(workspace, found["id"], spec)
            if not ok:
                print(message, file=sys.stderr)
                return 1
            if found["sign_in"] == "token":
                print(
                    f"Added {found['name']}. It reads {found['header_value']} where Raiker runs. {_NEXT_STEP}"
                )
                return 0
            if args.no_login:
                print(f"Added {found['name']}. Sign in with `raiker mcp login {found['id']}`.")
                return 0
            return login(workspace, found["id"], client_id=None, open_browser=not args.no_browser)
        if args.command == "login":
            return login(
                workspace, args.name, client_id=args.client_id, open_browser=not args.no_browser
            )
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
                else user_config_path()
                if args.source == "user"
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
            print(f"{_describe(row)}  scope={','.join(scopes_of(workspace, str(row['name'])))}")
            return 0
        if args.command == "logout":
            from raiker.control.service import RuntimeControlService

            result = RuntimeControlService(workspace).sign_out_mcp_server(
                None, str(row["server_id"])
            )
            print(
                f"Signed out of {args.name}."
                if result.ok
                else f"Not signed out ({result.reason_code})."
            )
            return 0 if result.ok else 1
        from raiker.control.service import RuntimeControlService

        result = RuntimeControlService(workspace).delete_mcp_server(
            None, str(row["server_id"]), expected_name=str(row["name"])
        )
        if result.ok:
            for scope in [args.scope] if args.scope else ["project", "user"]:
                path = scope_path(workspace, scope)
                if path and drop_scoped(path, args.name):
                    print(f"Removed {args.name} from {path}.")
        print(f"Removed {args.name}." if result.ok else f"Not removed ({result.reason_code}).")
        return 0 if result.ok else 1
    except McpConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
