"""Grants that name what they allow: one command, or one site.

Claude Code's allow rules read ``Bash(npm test:*)`` and ``WebFetch(domain:x)``.
The same two shapes live here, stored in a standing grant's ``scope_pattern``:

* ``cmd:<words>`` covers a shell command whose words start with exactly these
  words, as one plain command: ``cmd:npm test`` covers ``npm test`` and
  ``npm test -- --watch``, never ``npm test && rm x`` or ``npm install``.
* ``site:<host>`` covers a web read of exactly that host (``docs.python.org``,
  not ``evil.docs.python.org.example``).

Because each one names exactly what it allows, the owner may keep it until they
revoke it. Everything else about a grant still holds: only a person makes one,
critical actions are never covered, a deny setting still wins, and the command
or fetch still meets every check when it runs.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

COMMAND_PREFIX = "cmd:"
SITE_PREFIX = "site:"

SHELL_TOOLS = frozenset({"shell", "run_command", "shell_command"})
WEB_TOOLS = frozenset({"web_fetch", "web_extract"})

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
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")


def is_subject_pattern(pattern: str) -> bool:
    return pattern.startswith((COMMAND_PREFIX, SITE_PREFIX))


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


def site_of(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"}:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    return host if _HOST.fullmatch(host) else None


def pattern_for(tool_name: str, arguments: dict[str, Any]) -> str | None:
    """The pattern an "always allow" made from this action would store."""
    if tool_name in SHELL_TOOLS:
        prefix = command_prefix(str(arguments.get("command") or ""))
        return COMMAND_PREFIX + " ".join(prefix) if prefix else None
    if tool_name in WEB_TOOLS:
        host = site_of(arguments.get("url"))
        return SITE_PREFIX + host if host else None
    return None


def subject_covers(pattern: str, tool_name: str, arguments: dict[str, Any]) -> bool:
    """True when the action is exactly what *pattern* names."""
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
    if pattern.startswith(SITE_PREFIX):
        if tool_name not in WEB_TOOLS:
            return False
        return site_of(arguments.get("url")) == pattern[len(SITE_PREFIX) :]
    return False


def valid_pattern(pattern: str) -> bool:
    if pattern.startswith(COMMAND_PREFIX):
        words = pattern[len(COMMAND_PREFIX) :]
        return command_prefix(words) == words.split(" ")
    if pattern.startswith(SITE_PREFIX):
        host = pattern[len(SITE_PREFIX) :]
        return bool(_HOST.fullmatch(host))
    return False
