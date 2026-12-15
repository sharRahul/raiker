"""Notes Canvas — boards stored as JSON Canvas (``.canvas``) files in the notebook.

JSON Canvas is the open format Obsidian uses (https://jsoncanvas.org), so a
board made here opens there and the reverse. Raiker validates the parts it
draws and keeps every other field as written, so nothing another editor added
is lost on save. A save names the version it edited (``expected_mtime``); a
board changed elsewhere is a typed conflict. Canvas commits share a lock across
requests, and removal goes to ``.trash`` like a note.
"""

from __future__ import annotations

import json
import math
import os
import threading
import uuid
from pathlib import Path
from typing import Any

from raiker.notes.vault import NotesError, NotesVault, _move_no_replace

SUFFIX = ".canvas"
MAX_CANVAS_BYTES = 2_000_000
MAX_NODES = 2_000
MAX_EDGES = 4_000
NODE_TYPES = frozenset({"text", "file", "link", "group"})
SIDES = frozenset({"top", "right", "bottom", "left"})
# Each API request opens its own vault. Serialize canvas commits across them.
_canvas_writes = threading.Lock()


def resolve_canvas(vault: NotesVault, relative: str, *, must_exist: bool = False) -> Path:
    cleaned = relative.replace("\\", "/").strip().lstrip("/")
    if not cleaned or cleaned.startswith(".") or "/." in cleaned or ".." in cleaned.split("/"):
        raise NotesError("canvas_path_invalid")
    if not cleaned.lower().endswith(SUFFIX):
        cleaned += SUFFIX
    path = (vault.root / cleaned).resolve()
    if vault.root not in path.parents:
        raise NotesError("note_path_outside_vault")
    if must_exist and not path.is_file():
        raise NotesError("canvas_not_found")
    return path


def list_canvases(vault: NotesVault) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for directory, folders, names in os.walk(vault.root):
        folders[:] = sorted(folder for folder in folders if not folder.startswith("."))
        for name in sorted(names):
            if not name.startswith(".") and name.lower().endswith(SUFFIX):
                path = Path(directory) / name
                try:
                    if (path.is_symlink() and not path.resolve().is_relative_to(vault.root)) or not path.is_file():
                        continue
                    mtime = path.stat().st_mtime
                except (FileNotFoundError, RuntimeError):
                    continue
                found.append({"path": vault.relative(path), "name": path.stem, "mtime": mtime})
    return found


def _number(value: Any, field: str) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (
        isinstance(value, float) and not math.isfinite(value)
    ):
        raise NotesError(f"canvas_invalid:{field}")


def validate(doc: Any) -> dict[str, Any]:
    """Check the drawn parts; unknown fields stay untouched."""
    if not isinstance(doc, dict):
        raise NotesError("canvas_invalid:document")
    nodes = doc.get("nodes", [])
    edges = doc.get("edges", [])
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise NotesError("canvas_invalid:document")
    if len(nodes) > MAX_NODES or len(edges) > MAX_EDGES:
        raise NotesError("canvas_too_large")
    ids: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            raise NotesError("canvas_invalid:node")
        if node["id"] in ids:
            raise NotesError("canvas_invalid:duplicate_id")
        ids.add(node["id"])
        # A list or object here (a damaged import) is unhashable: a typed refusal, not a 500.
        if not isinstance(node.get("type"), str) or node["type"] not in NODE_TYPES:
            raise NotesError("canvas_invalid:node_type")
        for field in ("x", "y", "width", "height"):
            _number(node.get(field), field)
        if node["type"] == "text" and not isinstance(node.get("text", ""), str):
            raise NotesError("canvas_invalid:text")
        if node["type"] == "file" and not isinstance(node.get("file"), str):
            raise NotesError("canvas_invalid:file")
        if node["type"] == "link" and not isinstance(node.get("url"), str):
            raise NotesError("canvas_invalid:url")
    # Edges join nodes only: an edge id is never a valid endpoint.
    node_ids = set(ids)
    for edge in edges:
        if not isinstance(edge, dict) or not isinstance(edge.get("id"), str) or not edge["id"]:
            raise NotesError("canvas_invalid:edge")
        if edge["id"] in ids:
            raise NotesError("canvas_invalid:duplicate_id")
        ids.add(edge["id"])
        for end in ("fromNode", "toNode"):
            node_id = edge.get(end)
            if not isinstance(node_id, str) or node_id not in node_ids:
                raise NotesError("canvas_invalid:edge_end")
        for side in ("fromSide", "toSide"):
            if side in edge and (not isinstance(edge[side], str) or edge[side] not in SIDES):
                raise NotesError("canvas_invalid:edge_side")
    return {**doc, "nodes": nodes, "edges": edges}


def read_canvas(vault: NotesVault, relative: str) -> dict[str, Any]:
    path = resolve_canvas(vault, relative, must_exist=True)
    try:
        with path.open("rb") as file:
            before = os.fstat(file.fileno())
            raw = file.read(MAX_CANVAS_BYTES + 1)
            after = os.fstat(file.fileno())
    except FileNotFoundError as error:
        raise NotesError("canvas_not_found") from error
    if len(raw) > MAX_CANVAS_BYTES:
        raise NotesError("canvas_too_large")
    if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
        raise NotesError("note_changed_elsewhere")
    try:
        doc = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise NotesError("canvas_unreadable") from error
    doc = validate(doc)
    return {"path": vault.relative(path), "name": path.stem, "mtime": after.st_mtime, "document": doc}


def write_canvas(vault: NotesVault, relative: str, doc: Any, *, expected_mtime: float | None) -> dict[str, Any]:
    document = validate(doc)
    text = json.dumps(document, ensure_ascii=False, indent="\t") + "\n"
    if len(text.encode("utf-8")) > MAX_CANVAS_BYTES:
        raise NotesError("canvas_too_large")
    path = resolve_canvas(vault, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8", newline="\n")
        mtime = temporary.stat().st_mtime
        with _canvas_writes:
            if path.exists():
                if path.stat().st_mtime != expected_mtime:
                    raise NotesError("note_changed_elsewhere")
                if mtime == expected_mtime:
                    os.utime(temporary, (mtime, mtime + 0.001))
                    mtime = temporary.stat().st_mtime
                temporary.replace(path)
            elif expected_mtime is not None:
                raise NotesError("canvas_not_found")
            else:
                _move_no_replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return {"path": vault.relative(path), "name": path.stem, "mtime": mtime, "document": document}


def trash_canvas(vault: NotesVault, relative: str) -> str:
    path = resolve_canvas(vault, relative, must_exist=True)
    trash = vault.trash_path()
    trash.mkdir(exist_ok=True)
    trash = vault.trash_path()
    target = trash / path.name
    with _canvas_writes:
        if not path.is_file():
            raise NotesError("canvas_not_found")
        if target.exists():
            target = trash / f"{path.stem} {uuid.uuid4().hex[:8]}{SUFFIX}"
        _move_no_replace(path, target)
    return vault.relative(target)
