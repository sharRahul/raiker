"""A deferred tool the owner's request names is carried from the first call."""

from __future__ import annotations

from raiker.models.tool_projection import (
    ALWAYS_PROJECTED,
    DEFERRABLE_TOOL_NAMES,
    PRESELECT_LIMIT,
    PRESELECT_REPOSITORY_LIMIT,
    preselect_for_prompt,
)


def test_a_request_that_names_a_deferred_tool_reveals_it() -> None:
    assert "git_commit" in preselect_for_prompt("Commit my changes to the branch")
    assert preselect_for_prompt("read my outlook") == ("outlook_read",)
    assert preselect_for_prompt("show the document symbols in main.py") == ("document_symbols",)


def test_a_request_that_names_no_tool_reveals_nothing() -> None:
    for prompt in ("hello", "what is the weather in Paris", "", "   ", "check my calendar for today"):
        assert preselect_for_prompt(prompt) == ()


def test_a_shared_name_word_alone_reveals_nothing() -> None:
    # "git" and "read" are in many tool names and say nothing about which one.
    assert preselect_for_prompt("git") == ()
    assert preselect_for_prompt("read it") == ()


def test_only_deferred_tools_and_never_more_than_the_limit() -> None:
    picked = preselect_for_prompt(
        "commit push branch clone fetch log the diff files, read outlook and github"
    )
    repository = {name for name in picked if name.startswith(("git_", "github_"))} - {"git_clone", "git_log"}
    assert len(set(picked) - repository) <= PRESELECT_LIMIT
    assert len(repository) <= PRESELECT_REPOSITORY_LIMIT
    assert set(picked) <= DEFERRABLE_TOOL_NAMES
    assert not set(picked) & ALWAYS_PROJECTED


def test_an_issue_to_pull_request_task_carries_every_tool_it_needs() -> None:
    """FIXED-1706 — each one missing cost a search and a full reread of the prompt."""
    picked = preselect_for_prompt(
        "Read issue #1 in acme/demo, fetch, create the branch fix/a, commit the fix, push it "
        "and open a pull request."
    )
    assert set(picked) == {"github_read", "git_fetch", "git_branch", "git_commit", "git_push", "github_write"}


def test_a_tool_named_outright_is_carried() -> None:
    assert "git_push" in preselect_for_prompt("Call git_push now.")
    assert "github_write" in preselect_for_prompt("Open the PR.")
    assert preselect_for_prompt("what is the issue here?") == ()
