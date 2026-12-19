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
