"""Subagents defined in .raiker/agents/*.md narrow what a delegation may run."""

from __future__ import annotations

from pathlib import Path

import pytest

from raiker.agents.definitions import load_definitions
from raiker.agents.orchestration import SubagentSpecError
from raiker.tools.subagent_tools import SPAWNABLE_TOOLS, _parse_steps
from tests.directory_links import link_directory


def _write(root: Path, name: str, text: str) -> None:
    folder = root / ".raiker" / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")


def test_a_definition_is_read_with_its_tools_and_brief(tmp_path: Path) -> None:
    tool = sorted(SPAWNABLE_TOOLS)[0]
    _write(
        tmp_path,
        "scout.md",
        f"---\nname: scout\ndescription: Finds things.\ntools: {tool}\n---\nLook first.\n",
    )
    found = load_definitions(tmp_path, SPAWNABLE_TOOLS)
    assert found["scout"].tools == frozenset({tool})
    assert found["scout"].brief == "Look first."


def test_a_definition_naming_a_command_tool_is_refused_whole(tmp_path: Path) -> None:
    _write(tmp_path, "bad.md", "---\nname: bad\ntools: shell, read_file\n---\nx\n")
    assert "bad" not in load_definitions(tmp_path, SPAWNABLE_TOOLS)


def test_file_changes_may_be_listed_and_still_ask(tmp_path: Path) -> None:
    _write(tmp_path, "fixer.md", "---\nname: fixer\ntools: read_file, edit_file\nmodel: openai/gpt-4.1-mini\nmax_turns: 5\nmemory: project\n---\nFix it.\n")
    found = load_definitions(tmp_path, SPAWNABLE_TOOLS)["fixer"]
    assert found.tools == {"read_file", "edit_file"}
    assert (found.model, found.max_turns, found.memory) == ("openai/gpt-4.1-mini", 5, "project")


@pytest.mark.parametrize("line", ["memory: everywhere", "max_turns: lots", "model: not a model"])
def test_a_bad_optional_field_refuses_the_definition(tmp_path: Path, line: str) -> None:
    _write(tmp_path, "x.md", f"---\nname: x\n{line}\n---\nb\n")
    assert "x" not in load_definitions(tmp_path, SPAWNABLE_TOOLS)


def test_the_roster_lists_definitions_as_descriptions(tmp_path: Path) -> None:
    from raiker.agents.definitions import roster_prompt

    assert roster_prompt(tmp_path) is None
    _write(tmp_path, "scout.md", "---\nname: scout\ndescription: Finds code.\n---\nb\n")
    roster = roster_prompt(tmp_path)
    assert roster is not None and "- scout: Finds code." in roster


def test_no_tools_line_means_the_whole_read_only_set(tmp_path: Path) -> None:
    _write(tmp_path, "any.md", "---\nname: any\n---\nbrief\n")
    assert load_definitions(tmp_path, SPAWNABLE_TOOLS)["any"].tools == SPAWNABLE_TOOLS


def test_a_linked_folder_is_not_read(tmp_path: Path) -> None:
    real = tmp_path / "elsewhere"
    _write(real, "x.md", "---\nname: x\n---\nb\n")
    (tmp_path / ".raiker").mkdir()
    link_directory(tmp_path / ".raiker" / "agents", real / ".raiker" / "agents")
    assert load_definitions(tmp_path, SPAWNABLE_TOOLS) == {}


def test_steps_outside_the_definition_are_refused() -> None:
    first, second = sorted(SPAWNABLE_TOOLS)[:2]
    with pytest.raises(SubagentSpecError, match="not_in_agent_definition"):
        _parse_steps([{"tool_name": second, "arguments": {}}], frozenset({first}))
