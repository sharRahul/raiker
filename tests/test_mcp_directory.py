"""The connector directory: official remote MCP servers, added as Claude adds them."""

from __future__ import annotations

from pathlib import Path

import pytest

from raiker.cli import mcp as cli
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.runtime.mcp_directory import directory, entry
from raiker.runtime.mcp_endpoint_policy import evaluate_endpoint


def test_every_entry_is_an_https_endpoint_the_policy_allows() -> None:
    items = directory()
    assert len(items) >= 30
    for item in items:
        assert item["url"].startswith("https://")
        assert evaluate_endpoint(item["url"], resolve=False).allowed, item["id"]


def test_a_token_connector_names_a_variable_never_a_value() -> None:
    github = entry("github")
    assert github is not None and github["sign_in"] == "token"
    assert "${" in github["header_value"]


def test_install_adds_the_connector_unconnected(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bootstrap_owner("owner1", "Owner", workspace_root=tmp_path)
    ws = ["--workspace", str(tmp_path)]
    assert cli.main([*ws, "install", "notion", "--no-login"]) == 0
    assert cli.main([*ws, "install", "nope"]) == 2
    capsys.readouterr()
    assert cli.main([*ws, "list"]) == 0
    assert "https://mcp.notion.com/mcp" in capsys.readouterr().out
    assert cli.main([*ws, "directory"]) == 0
    assert "linear" in capsys.readouterr().out
