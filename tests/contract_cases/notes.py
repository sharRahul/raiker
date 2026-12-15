"""Contract cases for Raiker Notes."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from tests.contract_cases.base import Call, Cases


def _seed(ws: Path) -> None:
    root = ws / "Notes"
    (root / "Projects").mkdir(parents=True, exist_ok=True)
    (root / "Projects" / "Raiker.md").write_text("---\ntags:\n  - app\n---\n# Raiker\n", encoding="utf-8")
    (root / "Ideas.md").write_text("Raiker notes. [[Raiker]] #idea\n- [ ] link it\n", encoding="utf-8")


_BOARD = {
    "nodes": [
        {"id": "a", "type": "text", "text": "Plan", "x": 0, "y": 0, "width": 200, "height": 80},
        {"id": "b", "type": "file", "file": "Ideas.md", "x": 300, "y": 0, "width": 240, "height": 120},
    ],
    "edges": [{"id": "e", "fromNode": "a", "toNode": "b"}],
}


def _seed_board(ws: Path) -> None:
    _seed(ws)
    (ws / "Notes" / "Board.canvas").write_text(json.dumps(_BOARD), encoding="utf-8")


def _board(call: Call) -> object:
    def seed(ws: Path, _client: TestClient, _h: dict[str, str]) -> Call:
        _seed_board(ws)
        return call

    return seed


def _save_board(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _seed_board(ws)
    board = client.get("/api/notes/canvas?path=Board.canvas", headers=h).json()
    return "/api/notes/canvas", {"path": "Board.canvas", "document": _BOARD, "expected_mtime": board["mtime"]}


def _seeded(call: Call) -> object:
    def seed(ws: Path, _client: TestClient, _h: dict[str, str]) -> Call:
        _seed(ws)
        return call

    return seed


def _save(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _seed(ws)
    note = client.get("/api/notes/note?path=Ideas.md", headers=h).json()
    return "/api/notes/note", {"path": "Ideas.md", "content": "edited\n", "expected_mtime": note["mtime"]}


def _restore(ws: Path, client: TestClient, h: dict[str, str]) -> Call:
    _seed(ws)
    trashed = client.delete("/api/notes/note?path=Ideas.md", headers=h).json()["trashed"]
    return "/api/notes/restore", {"trashed": trashed, "path": "Ideas.md"}


def _relink(ws: Path, _client: TestClient, _h: dict[str, str]) -> Call:
    # After a rename whose backlink was not rewritten: the note has moved and
    # Ideas.md still says [[Raiker]], which now resolves to nothing.
    _seed(ws)
    (ws / "Notes" / "Projects" / "Raiker.md").rename(ws / "Notes" / "Projects" / "App.md")
    return "/api/notes/relink", {"from": "Projects/Raiker.md", "to": "Projects/App.md", "referrers": ["Ideas.md"]}


CASES: Cases = {
    ("GET", "/api/notes"): _seeded("/api/notes"),  # type: ignore[dict-item]
    ("GET", "/api/notes/note"): _seeded("/api/notes/note?path=Ideas.md"),  # type: ignore[dict-item]
    ("PUT", "/api/notes/note"): _save,
    ("POST", "/api/notes/note"): _seeded(("/api/notes/note", {"path": "New.md", "content": "# New\n"})),  # type: ignore[dict-item]
    ("DELETE", "/api/notes/note"): _seeded("/api/notes/note?path=Ideas.md"),  # type: ignore[dict-item]
    ("POST", "/api/notes/restore"): _restore,
    ("POST", "/api/notes/rename"): _seeded(("/api/notes/rename", {"from": "Projects/Raiker.md", "to": "Projects/App.md"})),  # type: ignore[dict-item]
    ("POST", "/api/notes/relink"): _relink,
    ("GET", "/api/notes/backlinks"): _seeded("/api/notes/backlinks?path=Projects/Raiker.md"),  # type: ignore[dict-item]
    ("POST", "/api/notes/link-mention"): _seeded(("/api/notes/link-mention", {"source": "Ideas.md", "line": 0, "target": "Projects/Raiker.md"})),  # type: ignore[dict-item]
    ("GET", "/api/notes/graph"): _seeded("/api/notes/graph"),  # type: ignore[dict-item]
    ("GET", "/api/notes/properties"): _seeded("/api/notes/properties"),  # type: ignore[dict-item]
    ("GET", "/api/notes/canvases"): _board("/api/notes/canvases"),  # type: ignore[dict-item]
    ("GET", "/api/notes/canvas"): _board("/api/notes/canvas?path=Board.canvas"),  # type: ignore[dict-item]
    ("PUT", "/api/notes/canvas"): _save_board,
    ("DELETE", "/api/notes/canvas"): _board("/api/notes/canvas?path=Board.canvas"),  # type: ignore[dict-item]
    ("GET", "/api/notes/search"): _seeded("/api/notes/search?q=raiker"),  # type: ignore[dict-item]
    ("POST", "/api/notes/daily"): _seeded("/api/notes/daily"),  # type: ignore[dict-item]
    ("GET", "/api/notes/resolve"): _seeded("/api/notes/resolve?target=raiker"),  # type: ignore[dict-item]
}
