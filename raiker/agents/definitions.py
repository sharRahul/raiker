"""Subagents defined in Markdown, as Claude Code's ``.claude/agents/*.md``.

A file in ``.raiker/agents/`` names a subagent the model may delegate to::

    ---
    name: code-scout
    description: Finds where something is defined and used.
    tools: search_files, read_file
    ---
    Look for definitions first, then call sites.

``tools`` narrows what that subagent may run; it can only narrow. Every tool
must also be in the spawnable read-only set, so a definition that names a write,
a command or a connector is refused whole rather than quietly trimmed. The body
is the subagent's standing brief and goes into its contract. Links, oversized
files and malformed front matter are skipped.
"""

from __future__ import annotations

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

AGENTS_DIR = ".raiker/agents"
MAX_FILE_BYTES = 16_384
MAX_FILES = 50
MAX_BRIEF_CHARS = 2_000
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


@dataclass(frozen=True)
class AgentDefinition:
    name: str
    description: str
    tools: frozenset[str]
    brief: str


def _front_matter(text: str) -> tuple[dict[str, str], str] | None:
    if not text.startswith("---\n"):
        return None
    head, sep, body = text[4:].partition("\n---")
    if not sep:
        return None
    fields: dict[str, str] = {}
    for line in head.splitlines():
        if not line.strip():
            continue
        key, colon, value = line.partition(":")
        if not colon:
            return None
        fields[key.strip().lower()] = value.strip()
    return fields, body.lstrip("-").lstrip("\n")


def load_definitions(
    workspace_root: str | Path, allowed: frozenset[str]
) -> dict[str, AgentDefinition]:
    """Every valid definition, by name. *allowed* is the spawnable tool set."""
    directory = Path(workspace_root) / AGENTS_DIR
    try:
        if stat.S_ISLNK(os.lstat(directory).st_mode):
            return {}
        names = sorted(n for n in os.listdir(directory) if n.endswith(".md"))[:MAX_FILES]
    except OSError:
        return {}
    found: dict[str, AgentDefinition] = {}
    for file_name in names:
        path = directory / file_name
        try:
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        parsed = _front_matter(text)
        if parsed is None:
            continue
        fields, body = parsed
        name = fields.get("name") or file_name[:-3]
        if not _NAME.match(name):
            continue
        listed = {t.strip() for t in fields.get("tools", "").split(",") if t.strip()}
        tools = frozenset(listed) if listed else allowed
        if not tools <= allowed:
            continue
        found[name] = AgentDefinition(
            name=name,
            description=fields.get("description", "")[:300],
            tools=tools,
            brief=body.strip()[:MAX_BRIEF_CHARS],
        )
    return found
