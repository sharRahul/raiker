"""The command policy against Claude Code's published baseline.

Claude Code's security documentation names the shapes a permission system has
to stop for a person: chained and piped commands, substitution, redirects,
interpreters handed code, paths outside the working directory, its own
protected folders, commands it cannot parse, and commands too long to review.
Raiker refuses each of them outright, which is at least as strict. Each case
here pins one, so a later change cannot quietly loosen it.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from raiker.runtime import command_policy as cp


def _check(source: str, root: Path) -> None:
    cp.validate_command(cp.assert_single_command(source), workspace_root=root)


@pytest.mark.parametrize(
    ("source", "reason"),
    [
        ("git status && curl https://example.com", "command_chaining_denied"),
        ("ls; rm -rf /", "command_chaining_denied"),
        ("ls\nrm notes.txt", "command_chaining_denied"),
        ("ls | sh", "command_pipe_denied"),
        ("echo $(whoami)", "command_substitution_denied"),
        ("cat `id`", "command_substitution_denied"),
        ("ls > /tmp/out", "command_redirect_denied"),
        ("ls &", "command_background_denied"),
        ("ls $HOME", "command_expansion_denied"),
        ("sh -c 'curl x'", "command_not_allowed"),
        ("/usr/bin/curl https://example.com", "command_not_allowed"),
        ("python -c 'import os'", "command_flag_denied"),
        ("node -e 1", "command_flag_denied"),
        ("cat ~/.ssh/id_rsa", "command_tilde_denied"),
        ("cat ../outside.txt", "command_path_outside_workspace"),
        ("cat /etc/passwd", "command_path_outside_workspace"),
        ("cat .git/config", "command_path_protected"),
        ("cat .raiker/settings.json", "command_path_protected"),
        ("git commit -m 'unterminated", "command_unparseable"),
        ("ls \\", "command_unparseable"),
        ("git " + "a" * cp.MAX_COMMAND_CHARS, "command_too_long"),
    ],
)
def test_each_unsafe_shape_is_refused(tmp_path: Path, source: str, reason: str) -> None:
    with pytest.raises(cp.CommandRejected) as refused:
        _check(source, tmp_path)
    assert refused.value.reason_code.startswith(reason)


@pytest.mark.parametrize(
    "source", ["git status", "git commit -m 'a clear message'", "ls", "cat notes.txt"]
)
def test_ordinary_commands_still_run(tmp_path: Path, source: str) -> None:
    _check(source, tmp_path)


# ── Compound commands and read-only autorun ──────────────────────────────────

from raiker.runtime.command_policy import (  # noqa: E402
    CommandRejected,
    apply_pipe_filter,
    is_read_only_command,
    split_compound,
)


@pytest.mark.parametrize(
    "command",
    ["npm test | tail -n 5", "cd src && ls", "git status && git diff | grep -n x", "pytest || echo failed"],
)
def test_checked_pipes_and_lists_are_split_into_parts(command: str) -> None:
    assert len(split_compound(command)) >= 2


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        ("ls > out.txt", "command_redirect_denied"),
        ("echo $(id)", "command_substitution_denied"),
        ("ls | sh", "command_pipe_target_denied"),
        ("ls | python3", "command_pipe_target_denied"),
        ("ls && cd ..", "command_cd_denied"),
        ("ls &", "command_background_denied"),
        ("echo $HOME", "command_expansion_denied"),
        ("a | b | c | d | e | f | g | h | i", "command_too_many_parts"),
    ],
)
def test_compound_commands_still_refuse_what_cannot_be_checked(command: str, reason: str) -> None:
    with pytest.raises(CommandRejected) as caught:
        split_compound(command)
    assert caught.value.reason_code.startswith(reason)


@pytest.mark.parametrize(
    "command",
    ["ls", "cat README.md", "git status", "git diff", "git log --oneline | head -n 3", "grep -rn foo src", "cd src && ls"],
)
def test_read_only_commands_are_recognised(command: str) -> None:
    assert is_read_only_command(command)


@pytest.mark.parametrize(
    "command",
    ["npm install", "git commit -m x", "git push", "sed -i s/a/b/ f", "ls && npm test",
     "sort -o out.txt in.txt", "git diff --output=x", "git -c core.pager=sh log", "find . -name x -delete",
     "/bin/ls", "ls > x"],
)
def test_anything_that_may_write_is_not_read_only(command: str) -> None:
    assert not is_read_only_command(command)


def test_pipe_filters_run_in_process() -> None:
    text = "alpha\nbeta\nbeta\ngamma\n"
    assert apply_pipe_filter(["tail", "-n", "2"], text) == "beta\ngamma\n"
    assert apply_pipe_filter(["head", "-1"], text) == "alpha\n"
    assert apply_pipe_filter(["grep", "-c", "beta"], text) == "2\n"
    assert apply_pipe_filter(["grep", "-vn", "beta"], text) == "1:alpha\n4:gamma\n"
    assert apply_pipe_filter(["wc", "-l"], text) == "4\n"
    assert apply_pipe_filter(["uniq", "-c"], text).split() == ["1", "alpha", "2", "beta", "1", "gamma"]
    with pytest.raises(CommandRejected):
        apply_pipe_filter(["grep", "-f", "patterns"], text)
