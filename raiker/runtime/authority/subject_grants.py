"""Grants that name what they allow: one command, or one MCP tool.

Claude Code's allow rule ``Bash(npm test:*)`` has the same shape, stored here
in a standing grant's ``scope_pattern``: ``cmd:<words>`` covers a shell command
whose words start with exactly these words, as one plain command.
``cmd:npm test`` covers ``npm test`` and ``npm test -- --watch``, never
``npm test && rm x`` or ``npm install``.

``mcp:<mcp__server__tool>`` covers calls to exactly that tool on that server,
like Claude's "Allow always" on an MCP tool. Its arguments are the server's
own; the tool must still be one the owner accepted and the server still
connected and not paused when it runs.

There is no per-site form. Claude Code offers one because it asks before each
new site; Raiker never asks before a web read (the egress policy and the deny
list in Web access decide), so a site rule would have nothing to stop asking.

Because it names exactly what it allows, the owner may keep it until they
revoke it. Everything else about a grant still holds: only a person makes one,
critical actions are never covered, a deny setting still wins, and the command
or fetch still meets every check when it runs.
"""

from __future__ import annotations

import re
from typing import Any

COMMAND_PREFIX = "cmd:"
MCP_PREFIX = "mcp:"
#: A per-site form briefly existed; a stored one is recognised and covers nothing.
_RETIRED_SITE_PREFIX = "site:"

SHELL_TOOLS = frozenset({"shell", "run_command", "shell_command"})

#: A first word that would make a prefix allow anything: interpreters and
#: programs that run another program, delete, or change who may do what.
_NEVER_PREFIX = frozenset(
    {
        "rm",
        "rmdir",
        "dd",
        "mkfs",
        "chmod",
        "chown",
        "mv",
        "cp",
        "ln",
        "git",
        "python",
        "python3",
        "node",
        "deno",
        "bun",
        "npx",
        "pip",
        "pip3",
    }
)
_PLAIN_WORD = re.compile(r"^[A-Za-z0-9_./:=@%+,-]+$")


def is_subject_pattern(pattern: str) -> bool:
    return pattern.startswith((COMMAND_PREFIX, MCP_PREFIX, _RETIRED_SITE_PREFIX))


def command_prefix(command: str) -> list[str] | None:
    """The words an "always allow" for *command* would cover, or None.

    The program and, when there is one, its first plain word (``npm test``,
    ``cargo build``, ``pytest tests``). A compound command, one with a leading
    ``cd``, a redirect, or a program that could run anything is not offered.
    For ``git`` the read-only list already runs without asking, and anything
    else in git changes history, so it is never offered here.
    """
    from raiker.runtime.command_policy import INTERPRETERS, CommandRejected, split_compound

    try:
        parts = split_compound(command)
    except CommandRejected:
        return None
    if len(parts) != 1:
        return None
    argv = list(parts[0].argv)
    if not argv or not all(_PLAIN_WORD.fullmatch(word) for word in argv):
        return None
    program = argv[0]
    if "/" in program or program in INTERPRETERS or program in _NEVER_PREFIX or program == "cd":
        return None
    if len(argv) > 1 and not argv[1].startswith("-"):
        return argv[:2]
    return argv[:1]


def _mcp_tool(name: str) -> bool:
    from raiker.tools.mcp_tools import parse_mcp_tool_name

    return parse_mcp_tool_name(name) is not None


def pattern_for(tool_name: str, arguments: dict[str, Any]) -> str | None:
    """The pattern an "always allow" made from this action would store."""
    if _mcp_tool(tool_name):
        return MCP_PREFIX + tool_name
    if tool_name in SHELL_TOOLS:
        prefix = command_prefix(str(arguments.get("command") or ""))
        return COMMAND_PREFIX + " ".join(prefix) if prefix else None
    return None


def subject_covers(pattern: str, tool_name: str, arguments: dict[str, Any]) -> bool:
    """True when the action is exactly what *pattern* names."""
    if pattern.startswith(MCP_PREFIX):
        return _mcp_tool(tool_name) and pattern[len(MCP_PREFIX) :] == tool_name
    if pattern.startswith(COMMAND_PREFIX):
        if tool_name not in SHELL_TOOLS:
            return False
        words = pattern[len(COMMAND_PREFIX) :].split(" ")
        from raiker.runtime.command_policy import CommandRejected, split_compound

        try:
            parts = split_compound(str(arguments.get("command") or ""))
        except CommandRejected:
            return False
        if len(parts) != 1:
            return False
        argv = list(parts[0].argv)
        return bool(words) and argv[: len(words)] == words
    return False


def valid_pattern(pattern: str) -> bool:
    if pattern.startswith(MCP_PREFIX):
        return _mcp_tool(pattern[len(MCP_PREFIX) :])
    if pattern.startswith(COMMAND_PREFIX):
        words = pattern[len(COMMAND_PREFIX) :]
        return command_prefix(words) == words.split(" ")
    return False
