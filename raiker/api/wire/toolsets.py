"""What the toolset routes answer with."""

from __future__ import annotations

from typing_extensions import TypedDict


class ToolsetView(TypedDict):
    toolset_id: str
    name: str
    description: str
    #: Exact tool names. Planning, questions, help and tool search are always kept and not listed.
    tools: list[str]
    #: A set Raiker ships: it can be used and copied, never edited or removed.
    builtin: bool
    #: `damaged` when the stored list cannot be read; the set then keeps no optional tool.
    problem: str | None
    #: The messaging channels using it, by name. Such a set cannot be removed.
    used_by_channels: list[str]
    used_by_conversations: int


class ToolsetTool(TypedDict):
    tool: str
    label: str
    group: str


class ToolsetList(TypedDict):
    toolsets: list[ToolsetView]
    #: Every tool a set may name, grouped as the editor lists them.
    tools: list[ToolsetTool]
    #: The toolset of the conversation asked about; null is all tools.
    selected_id: str | None


class ToolsetRemoved(TypedDict):
    ok: bool
    toolset_id: str
    #: Conversations that used it. Their next turn has no optional tools until another is chosen.
    conversations: int
