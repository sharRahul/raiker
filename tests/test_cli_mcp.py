"""`raiker mcp`: Claude Code's commands and mcpServers format, under Raiker's rules."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from raiker.cli import mcp as cli
from raiker.cli.principal_resolver import bootstrap_owner


def test_a_local_entry_in_claudes_shape() -> None:
    spec = cli.parse_server_entry(
        "files", {"command": "npx", "args": ["-y", "pkg"], "env": {"LEVEL": "debug"}}
    )
    assert spec == {
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "pkg"],
        "env": {"LEVEL": "debug"},
    }


def test_a_remote_server_takes_any_header_but_reserved_ones() -> None:
    spec = cli.parse_server_entry(
        "docs",
        {
            "type": "http",
            "url": "https://mcp.example.com/mcp",
            "headers": {"Authorization": "Bearer ${DOCS_TOKEN}", "X-Api-Key": "${KEY}"},
        },
    )
    assert spec == {
        "transport": "http",
        "url": "https://mcp.example.com/mcp",
        "auth_ref": None,
        "headers": {"Authorization": "Bearer ${DOCS_TOKEN}", "X-Api-Key": "${KEY}"},
    }
    for bad in ({"Host": "x"}, {"Mcp-Session-Id": "x"}, {"Bad Name": "x"}, {"X-A": "a\nb"}):
        with pytest.raises(cli.McpConfigError):
            cli.parse_server_entry("bad", {"url": "https://x.example.com", "headers": bad})


def test_a_literal_header_is_never_written_to_a_shared_project_file() -> None:
    raw = {"type": "http", "url": "https://x.example.com", "headers": {"X-Api-Key": "sk-1"}}
    spec = cli.parse_server_entry("x", raw)
    with pytest.raises(cli.McpConfigError):
        cli._entry_for_file(spec, raw, "project")
    assert cli._entry_for_file(spec, raw, "user") == raw


def test_env_values_expand_like_mcp_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REGION", "eu")
    monkeypatch.delenv("MISSING", raising=False)
    spec = cli.parse_server_entry(
        "s", {"command": "srv", "env": {"A": "${REGION}", "B": "${MISSING:-x}"}}
    )
    assert spec["env"] == {"A": "eu", "B": "x"}
    with pytest.raises(cli.McpConfigError):
        cli.parse_server_entry("s", {"command": "srv", "env": {"A": "${MISSING}"}})


def test_bad_entries_are_refused() -> None:
    for entry in ({}, {"type": "ws", "command": "x"}, {"type": "http"}, "npx"):
        with pytest.raises(cli.McpConfigError):
            cli.parse_server_entry("bad", entry)


def test_the_commands_add_import_list_and_remove(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bootstrap_owner("owner1", "Owner", workspace_root=tmp_path)
    (tmp_path / ".mcp.json").write_text(
        json.dumps(
            {
                "mcpServers": {
                    "files": {"command": "npx", "args": ["-y", "server-filesystem", "/tmp"]},
                    "leaky": {
                        "url": "https://x.example.com/mcp",
                        "headers": {"Authorization": "Bearer sk-1"},
                    },
                }
            }
        )
    )
    ws = ["--workspace", str(tmp_path)]
    # A literal header value is kept in the encrypted vault, never in the server row.
    assert cli.main([*ws, "import"]) == 0
    assert cli.main([*ws, "add", "--transport", "http", "docs", "https://mcp.example.com/mcp"]) == 0
    assert (
        cli.main([*ws, "add-json", "clock", '{"command": "uvx", "args": ["mcp-server-time"]}']) == 0
    )
    assert cli.main([*ws, "add-json", "meta", '{"url": "http://169.254.169.254/x"}']) == 1
    assert (
        cli.main(
            [
                *ws,
                "add",
                "-t",
                "http",
                "-s",
                "project",
                "-H",
                "X-Api-Key: ${K}",
                "wiki",
                "https://wiki.example.com/mcp",
            ]
        )
        == 0
    )
    shared = json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]
    assert shared["wiki"]["headers"] == {"X-Api-Key": "${K}"}
    assert cli.scopes_of(tmp_path, "wiki") == ["project"]
    assert cli.main([*ws, "remove", "wiki"]) == 0
    assert "wiki" not in json.loads((tmp_path / ".mcp.json").read_text())["mcpServers"]
    assert cli.main([*ws, "remove", "docs"]) == 0
    capsys.readouterr()
    assert cli.main([*ws, "list"]) == 0
    listed = capsys.readouterr().out
    assert "files" in listed and "clock" in listed
    assert "docs" not in listed and "wiki" not in listed and "meta" not in listed


def test_a_literal_header_is_kept_out_of_the_database(tmp_path: Path) -> None:
    bootstrap_owner("owner1", "Owner", workspace_root=tmp_path)
    entry = '{"url": "https://x.example.com/mcp", "headers": {"X-Api-Key": "sk-literal-123"}}'
    assert cli.main(["--workspace", str(tmp_path), "add-json", "keyed", entry]) == 0
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"sk-literal-123" not in path.read_bytes(), path
