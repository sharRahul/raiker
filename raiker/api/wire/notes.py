"""Wire shapes for Raiker Notes."""

from __future__ import annotations

from typing import Any, NotRequired

from typing_extensions import TypedDict


class NoteFileView(TypedDict):
    path: str
    name: str
    mtime: float
    size: int


class NoteTagCount(TypedDict):
    tag: str
    count: int


class NotesIndex(TypedDict):
    root: str
    notes: list[NoteFileView]
    tags: list[NoteTagCount]


class NoteHeading(TypedDict):
    level: int
    text: str
    line: int


class NoteTask(TypedDict):
    text: str
    done: bool
    line: int


class NoteLink(TypedDict):
    target: str
    heading: str
    block: str
    alias: str
    embed: bool
    line: int
    resolved: str | None


class NoteView(TypedDict):
    path: str
    name: str
    content: str
    mtime: float
    properties: dict[str, Any]
    tags: list[str]
    aliases: list[str]
    headings: list[NoteHeading]
    tasks: list[NoteTask]
    links: list[NoteLink]
    links_updated: int
    #: Notes whose links to a renamed note could not be rewritten.
    links_failed: NotRequired[list[str]]


class NoteMention(TypedDict):
    path: str
    name: str
    line: int
    context: str
    match: str


class NoteBacklinks(TypedDict):
    path: str
    linked: list[NoteMention]
    unlinked: list[NoteMention]


class NoteGraphNode(TypedDict):
    path: str
    name: str
    links_in: int


class NoteGraphEdge(TypedDict):
    source: str
    target: str


class NoteGraph(TypedDict):
    nodes: list[NoteGraphNode]
    edges: list[NoteGraphEdge]
    unresolved: list[str]


class NotePropertyRow(TypedDict):
    path: str
    name: str
    mtime: float
    tags: list[str]
    properties: dict[str, Any]


class NotePropertyTable(TypedDict):
    """Notes follow-up — every note's properties, for Bases-style views."""

    keys: list[str]
    rows: list[NotePropertyRow]


class NoteCanvasEntry(TypedDict):
    path: str
    name: str
    mtime: float


class NoteCanvasList(TypedDict):
    """Notes Canvas — every ``.canvas`` board in the notebook."""

    canvases: list[NoteCanvasEntry]


class NoteCanvasView(TypedDict):
    """One JSON Canvas board; ``document`` keeps every field as written."""

    path: str
    name: str
    mtime: float
    document: dict[str, Any]


class NoteCanvasTrashed(TypedDict):
    trashed: str


class NoteSearchHit(TypedDict):
    path: str
    name: str
    line: int | None
    snippet: str
    mtime: float


class NoteTrashed(TypedDict):
    ok: bool
    trashed: str


class NoteRestored(TypedDict):
    ok: bool
    path: str


class NoteResolved(TypedDict):
    path: str | None
