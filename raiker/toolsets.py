# SPDX-License-Identifier: Apache-2.0
"""Named toolsets: which tools a turn is offered, and never more than it had.

A toolset is a name and a list of tools. The owner picks one in the composer or
on a messaging channel; *All tools* is having none. What keeps it safe:

* **It only narrows.** A set is intersected with what the turn could already
  use (:func:`permits`). It writes no gate, no decision mode and no approval, so
  a tool in the set is still withheld, asked about or refused exactly as before.
* **It holds at execution.** The broker refuses a tool outside the set
  (``tool_not_in_toolset``) however the call arrived, so hiding it from the
  model is a convenience and not the boundary.
* **It fails closed.** A set that is missing or unreadable permits only
  :data:`ALWAYS_KEPT` and records why. It never means *All tools*.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from raiker.contracts.ids import new_id, utc_now
from raiker.models.tool_registry import MODEL_EXPOSED_TOOLS, TOOL_LABEL_BY_TOOL
from raiker.personas import FAMILIES, FAMILY_LABELS
from raiker.tools.mcp_tools import is_mcp_tool

#: Tools every set keeps. They ask the owner, plan, read Raiker's own help and
#: look up schemas; none of them reaches the owner's data or leaves the turn.
ALWAYS_KEPT: frozenset[str] = frozenset({"ask_owner_question", "help_read", "tool_search", "update_plan"})

#: One entry for every tool a connected MCP server offers. Their names come from
#: the servers, so a set names the group and each server's own controls decide.
CONNECTED_SERVERS = "mcp_servers"

#: What a client sends to mean *no toolset*. Reserved: no stored set has it.
ALL_TOOLS = "all"

_READ_FILES = ("read_file", "list_directory", "stat_path", "glob", "grep", "diff_files")
_RECALL = ("memory_search", "conversation_search", "note_search", "note_read")
_SKILLS = ("skill_load", "skill_search")

#: The sets Raiker ships: reviewed here, by exact tool name. No remote or cloud
#: execution, no page actions, and no `create_task`: a task it filed would run
#: later, outside the set.
BUILT_IN: dict[str, dict[str, Any]] = {
    "research": {
        "name": "Research",
        "description": "Search and read the web, your files and your notes. Changes nothing except a new document.",
        "tools": (
            "web_search", "web_fetch", "web_extract", "weather_lookup",
            *_READ_FILES, *_RECALL, "memory_get", "memory_list", "memory_reflect", "knowledge_graph",
            "create_document", "consult_advisor", "spawn_subagent", *_SKILLS,
        ),
    },
    "coding": {
        "name": "Coding",
        "description": "Read and change project files, run commands and tests, and use Git and GitHub.",
        "tools": (
            *_READ_FILES, "write_file", "edit_file", "apply_patch", "create_document", "rename_symbol",
            "code_map_search", "code_map_references", "document_symbols", "find_definition", "diagnostics",
            "shell", "run_command", "run_tests", "background_run",
            "git_status", "git_diff", "git_log", "git_branch", "git_commit", "git_fetch", "git_clone", "git_push",
            "github_read", "github_write", "web_search", "web_fetch",
            *_RECALL, "record_lesson", "consult_advisor", "spawn_subagent", *_SKILLS,
        ),
    },
    "messaging": {
        "name": "Messaging",
        "description": "Read and write mail, calendars and connected services, with your memory and notes for context.",
        "tools": (
            "outlook_read", "outlook_write", "connector_read", "connector_write", "suggest_connection",
            *_RECALL, *_SKILLS,
        ),
    },
}

#: Tools that belong with a persona family for display but are never withheld by one.
_SHOWN_WITH: dict[str, str] = {
    "note_read": "files", "note_search": "files", "memory_reflect": "memory", "knowledge_graph": "memory",
}

#: Two command tools share one transcript label; side by side they need telling apart.
_PLAIN_LABEL: dict[str, str] = {
    "shell": "Run a shell command", "run_command": "Run commands you granted for the conversation",
}

MAX_TOOLSETS = 50
MAX_NAME = 40
MAX_DESCRIPTION = 200


class ToolsetError(ValueError):
    """A toolset that cannot be saved or removed; ``code`` is the stable reason."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Toolset:
    toolset_id: str
    name: str
    description: str
    tools: tuple[str, ...]
    builtin: bool = False
    #: ``damaged`` when the stored list cannot be read; the set then keeps nothing.
    problem: str | None = None
    channels: tuple[str, ...] = field(default=())
    conversations: int = 0

    def public(self) -> dict[str, Any]:
        return {
            "toolset_id": self.toolset_id,
            "name": self.name,
            "description": self.description,
            "tools": list(self.tools),
            "builtin": self.builtin,
            "problem": self.problem,
            "used_by_channels": list(self.channels),
            "used_by_conversations": self.conversations,
        }


def choosable_tools() -> tuple[str, ...]:
    """Every name a set may hold, in a stable order."""
    return (*sorted(MODEL_EXPOSED_TOOLS - ALWAYS_KEPT), CONNECTED_SERVERS)


def tool_catalogue() -> list[dict[str, str]]:
    """The choosable tools with a label and the group the editor lists them under."""
    family_of = {tool: family for family, entry in FAMILIES.items() for tool in entry["tools"]} | _SHOWN_WITH
    order = [*FAMILY_LABELS.values(), "Other", "Connected servers"]
    rows = [
        {
            "tool": tool,
            "label": "Tools from connected MCP servers" if tool == CONNECTED_SERVERS
            else _PLAIN_LABEL.get(tool) or TOOL_LABEL_BY_TOOL.get(tool, tool.replace("_", " ")),
            "group": "Connected servers" if tool == CONNECTED_SERVERS
            else FAMILY_LABELS.get(family_of.get(tool, ""), "Other"),
        }
        for tool in choosable_tools()
    ]
    return sorted(rows, key=lambda row: (order.index(row["group"]), row["label"].lower()))


# ── Narrowing ────────────────────────────────────────────────────────────────


def permits(allowed: Collection[str] | None, tool_name: str) -> bool:
    """Whether a set lets this tool through. ``None`` is no set, never a broken one."""
    if allowed is None or tool_name in ALWAYS_KEPT or tool_name in allowed:
        return True
    return CONNECTED_SERVERS in allowed and is_mcp_tool(tool_name)


def withheld_tools(allowed: Collection[str] | None) -> frozenset[str]:
    """The built-in tools a set leaves out."""
    return frozenset(tool for tool in MODEL_EXPOSED_TOOLS if not permits(allowed, tool))


def allowed_by(record: object) -> frozenset[str] | None:
    """The tools a turn's record keeps: ``None`` for no record, nothing for a damaged one."""
    if record is None:
        return None
    tools = record.get("tools") if isinstance(record, Mapping) else None
    if not isinstance(tools, list) or not all(isinstance(tool, str) for tool in tools):
        return frozenset()
    return frozenset(tools)


# ── What a turn carries ──────────────────────────────────────────────────────


def _broken(toolset_id: str, problem: str) -> dict[str, Any]:
    return {"toolset_id": toolset_id, "name": "", "tools": [], "problem": problem}


def turn_record(store: Any, user_id: str | None, *toolset_ids: str | None) -> dict[str, Any] | None:
    """What a turn records about its toolset, or ``None`` when none was chosen.

    Several ids (a channel's set and the conversation's own) are intersected, so
    neither choice can undo the other.
    """
    record: dict[str, Any] | None = None
    for toolset_id in dict.fromkeys(toolset_ids):
        if not toolset_id or toolset_id == ALL_TOOLS:
            continue
        try:
            found = get_toolset(store, user_id, toolset_id)
        except Exception:  # noqa: BLE001 - a set that cannot be read keeps nothing
            found, problem = None, "damaged"
        else:
            problem = "missing"
        one: dict[str, Any] = (
            _broken(toolset_id, problem)
            if found is None
            else {
                "toolset_id": found.toolset_id, "name": found.name,
                "tools": sorted(found.tools), "problem": found.problem,
            }
        )
        if record is None:
            record = one
            continue
        record = {
            "toolset_id": record["toolset_id"],
            "name": " and ".join(name for name in (record["name"], one["name"]) if name),
            "tools": sorted(set(record["tools"]) & set(one["tools"])),
            "problem": record["problem"] or one["problem"],
        }
    return record


def session_record(store: Any, session_id: str) -> dict[str, Any] | None:
    """The record for the set a conversation was last given."""
    try:
        session = store.load_session(session_id) or {}
    except Exception:  # noqa: BLE001 - an unreadable choice is not *All tools*
        return _broken("", "damaged")
    return turn_record(store, session.get("user_id"), session.get("toolset_id"))


def system_message(record: Mapping[str, Any]) -> str:
    """What the model is told, so it says what it could not do instead of retrying."""
    if record.get("problem"):
        return (
            "The toolset the owner chose for this turn could not be read, so this turn has no optional "
            "tools. Say so plainly, answer from what you already have, and tell the owner to choose "
            "another toolset under Tools."
        )
    return (
        f"The owner chose the {record.get('name')!r} toolset for this turn. Tools outside it cannot run, "
        "and it grants nothing: permissions and approvals apply as usual. If the request needs a tool "
        "that is not available, say which kind of work was left out and that the owner can change the "
        "toolset under Tools."
    )


# ── Storage ──────────────────────────────────────────────────────────────────


def _built_in(toolset_id: str) -> Toolset | None:
    entry = BUILT_IN.get(toolset_id)
    if entry is None:
        return None
    return Toolset(toolset_id, entry["name"], entry["description"], tuple(entry["tools"]), builtin=True)


def _row(row: Mapping[str, Any]) -> Toolset:
    problem: str | None = None
    try:
        parsed = json.loads(str(row["tools_json"]))
    except ValueError:
        parsed = None
    if not isinstance(parsed, list) or not all(isinstance(item, str) for item in parsed):
        parsed, problem = [], "damaged"
    # A stored name this build no longer has is dropped: it narrows, never widens.
    known = set(choosable_tools())
    return Toolset(
        str(row["toolset_id"]), str(row["name"]), str(row["description"] or ""),
        tuple(tool for tool in parsed if tool in known), problem=problem,
    )


def get_toolset(store: Any, user_id: str | None, toolset_id: str) -> Toolset | None:
    built_in = _built_in(toolset_id)
    if built_in is not None:
        return built_in
    if not user_id:
        return None
    with store.connect() as connection:
        row = connection.execute(
            "SELECT * FROM toolsets WHERE user_id = ? AND toolset_id = ?", (user_id, toolset_id)
        ).fetchone()
    return _row(row) if row is not None else None


def _usage(connection: Any, user_id: str) -> tuple[dict[str, list[str]], dict[str, int]]:
    channels: dict[str, list[str]] = {}
    for row in connection.execute(
        "SELECT p.toolset_id AS toolset_id, p.display_name AS name, p.connector_id AS connector "
        "FROM channel_pairings p WHERE p.toolset_id IS NOT NULL ORDER BY p.display_name"
    ).fetchall():
        channels.setdefault(str(row["toolset_id"]), []).append(str(row["name"] or row["connector"]))
    conversations = {
        str(row["toolset_id"]): int(row["n"])
        for row in connection.execute(
            "SELECT toolset_id, count(*) AS n FROM sessions "
            "WHERE user_id = ? AND toolset_id IS NOT NULL GROUP BY toolset_id",
            (user_id,),
        ).fetchall()
    }
    return channels, conversations


def list_toolsets(store: Any, user_id: str) -> list[Toolset]:
    """The built-in sets, then the owner's own by name, each with what uses it."""
    from dataclasses import replace

    with store.connect() as connection:
        rows = connection.execute(
            "SELECT * FROM toolsets WHERE user_id = ? ORDER BY name COLLATE NOCASE", (user_id,)
        ).fetchall()
        channels, conversations = _usage(connection, user_id)
    built_in = [found for name in BUILT_IN if (found := _built_in(name)) is not None]
    return [
        replace(
            one, channels=tuple(channels.get(one.toolset_id, ())),
            conversations=conversations.get(one.toolset_id, 0),
        )
        for one in (*built_in, *(_row(row) for row in rows))
    ]


def validate_tools(value: object) -> tuple[str, ...]:
    """A de-duplicated list of known tool names, in catalogue order."""
    if not isinstance(value, list | tuple) or not all(isinstance(item, str) for item in value):
        raise ToolsetError("invalid_toolset_tools")
    chosen: Iterable[str] = set(value) - ALWAYS_KEPT
    known = choosable_tools()
    unknown = sorted(set(chosen) - set(known))
    if unknown:
        raise ToolsetError(f"unknown_tool:{unknown[0]}")
    if not chosen:
        raise ToolsetError("toolset_tools_required")
    return tuple(tool for tool in known if tool in chosen)


def _clean(fields: Mapping[str, Any]) -> tuple[str, str, str]:
    name = " ".join(str(fields.get("name") or "").split())
    if not name:
        raise ToolsetError("toolset_name_required")
    if len(name) > MAX_NAME:
        raise ToolsetError("toolset_name_too_long")
    description = " ".join(str(fields.get("description") or "").split())
    if len(description) > MAX_DESCRIPTION:
        raise ToolsetError("toolset_description_too_long")
    return name, description, json.dumps(list(validate_tools(fields.get("tools"))))


def _refuse_taken_name(connection: Any, user_id: str, name: str, toolset_id: str) -> None:
    reserved = {"all tools", *(str(entry["name"]).lower() for entry in BUILT_IN.values())}
    row = connection.execute(
        "SELECT toolset_id FROM toolsets WHERE user_id = ? AND lower(name) = lower(?)", (user_id, name)
    ).fetchone()
    if name.lower() in reserved or (row is not None and str(row["toolset_id"]) != toolset_id):
        raise ToolsetError("toolset_name_taken")


def create_toolset(store: Any, user_id: str, fields: Mapping[str, Any]) -> Toolset:
    name, description, tools_json = _clean(fields)
    toolset_id, now = new_id("toolset_"), utc_now()
    with store.connect() as connection:
        count = connection.execute("SELECT count(*) FROM toolsets WHERE user_id = ?", (user_id,)).fetchone()[0]
        if int(count) >= MAX_TOOLSETS:
            raise ToolsetError("too_many_toolsets")
        _refuse_taken_name(connection, user_id, name, toolset_id)
        connection.execute(
            "INSERT INTO toolsets (toolset_id, user_id, name, description, tools_json, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (toolset_id, user_id, name, description, tools_json, now, now),
        )
    found = get_toolset(store, user_id, toolset_id)
    assert found is not None
    return found


def update_toolset(store: Any, user_id: str, toolset_id: str, fields: Mapping[str, Any]) -> Toolset | None:
    """Replace one of the owner's sets. Turns already running keep the list they started with."""
    if toolset_id in BUILT_IN:
        raise ToolsetError("toolset_built_in")
    name, description, tools_json = _clean(fields)
    with store.connect() as connection:
        if connection.execute(
            "SELECT 1 FROM toolsets WHERE user_id = ? AND toolset_id = ?", (user_id, toolset_id)
        ).fetchone() is None:
            return None
        _refuse_taken_name(connection, user_id, name, toolset_id)
        connection.execute(
            "UPDATE toolsets SET name = ?, description = ?, tools_json = ?, updated_at = ? "
            "WHERE user_id = ? AND toolset_id = ?",
            (name, description, tools_json, utc_now(), user_id, toolset_id),
        )
    return get_toolset(store, user_id, toolset_id)


def delete_toolset(store: Any, user_id: str, toolset_id: str) -> bool:
    """Remove a set no channel uses.

    A channel runs with nobody watching, so its set cannot go from under it. A
    conversation that used the set keeps pointing at it, and its next turn then
    has no optional tools until the owner chooses again.
    """
    if toolset_id in BUILT_IN:
        raise ToolsetError("toolset_built_in")
    with store.connect() as connection:
        if connection.execute(
            "SELECT 1 FROM toolsets WHERE user_id = ? AND toolset_id = ?", (user_id, toolset_id)
        ).fetchone() is None:
            return False
        if connection.execute(
            "SELECT 1 FROM channel_pairings WHERE toolset_id = ? LIMIT 1", (toolset_id,)
        ).fetchone() is not None:
            raise ToolsetError("toolset_in_use")
        connection.execute(
            "DELETE FROM toolsets WHERE user_id = ? AND toolset_id = ?", (user_id, toolset_id)
        )
    return True
