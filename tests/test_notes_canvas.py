"""NOTES_PLAN — Canvas boards as JSON Canvas files: portable, version-checked, lossless."""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from raiker.notes import canvas
from raiker.notes.vault import NotesError, NotesVault


def _board() -> dict[str, object]:
    return {
        "nodes": [
            {"id": "a", "type": "text", "text": "Plan", "x": 0, "y": 0, "width": 200, "height": 80, "color": "4"},
            {"id": "b", "type": "file", "file": "Ideas.md", "x": 300, "y": 0, "width": 240, "height": 120},
        ],
        "edges": [{"id": "e", "fromNode": "a", "toNode": "b", "toSide": "left", "label": "next"}],
    }


def test_create_read_and_keep_unknown_fields(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    doc = {**_board(), "x-other-editor": {"kept": True}}
    saved = canvas.write_canvas(vault, "Boards/Plan", doc, expected_mtime=None)
    assert saved["path"] == "Boards/Plan.canvas"
    on_disk = json.loads((vault.root / "Boards" / "Plan.canvas").read_text(encoding="utf-8"))
    assert on_disk["x-other-editor"] == {"kept": True}
    assert on_disk["nodes"][0]["color"] == "4"
    assert canvas.list_canvases(vault) == [
        {"path": "Boards/Plan.canvas", "name": "Plan", "mtime": saved["mtime"]}
    ]
    assert canvas.read_canvas(vault, "Boards/Plan.canvas")["document"]["edges"][0]["label"] == "next"


def test_a_board_changed_elsewhere_is_a_conflict(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    saved = canvas.write_canvas(vault, "Plan", _board(), expected_mtime=None)
    with pytest.raises(NotesError, match="note_changed_elsewhere"):
        canvas.write_canvas(vault, "Plan", _board(), expected_mtime=saved["mtime"] - 5)
    with pytest.raises(NotesError):
        canvas.write_canvas(vault, "Plan", _board(), expected_mtime=None)
    again = canvas.write_canvas(vault, "Plan", {"nodes": [], "edges": []}, expected_mtime=saved["mtime"])
    assert again["document"]["nodes"] == []


def test_read_keeps_the_revision_of_the_bytes_it_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = NotesVault(tmp_path / "Notes")
    first = canvas.write_canvas(vault, "Plan", _board(), expected_mtime=None)
    path = vault.root / "Plan.canvas"
    replacement = tmp_path / "replacement.canvas"
    replacement.write_text('{"nodes": [], "edges": []}', encoding="utf-8")
    os.utime(replacement, (first["mtime"] + 10, first["mtime"] + 10))
    loads = json.loads

    def replace_during_parse(raw: str) -> object:
        replacement.replace(path)
        return loads(raw)

    with monkeypatch.context() as patch:
        patch.setattr(canvas.json, "loads", replace_during_parse)
        read = canvas.read_canvas(vault, "Plan")

    assert (read["mtime"], read["document"]) == (first["mtime"], first["document"])
    with pytest.raises(NotesError, match="note_changed_elsewhere"):
        canvas.write_canvas(vault, "Plan", read["document"], expected_mtime=read["mtime"])


def test_two_requests_cannot_publish_edits_to_the_same_revision(tmp_path: Path) -> None:
    root = tmp_path / "Notes"
    first = canvas.write_canvas(NotesVault(root), "Plan", _board(), expected_mtime=None)

    def write(name: str) -> str:
        try:
            canvas.write_canvas(NotesVault(root), "Plan", {**_board(), "name": name}, expected_mtime=first["mtime"])
        except NotesError as error:
            return str(error)
        return "saved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(write, ("first edit", "second edit"))) == ["note_changed_elsewhere", "saved"]


@pytest.mark.parametrize(
    "doc",
    [
        {"nodes": [{"id": "a", "type": "shape", "x": 0, "y": 0, "width": 1, "height": 1}], "edges": []},
        {"nodes": [{"id": "a", "type": "text", "x": "0", "y": 0, "width": 1, "height": 1}], "edges": []},
        {"nodes": [], "edges": [{"id": "e", "fromNode": "a", "toNode": "b"}]},
        {"nodes": [], "edges": [{"id": "e", "fromNode": [], "toNode": "b"}]},
        {"nodes": [
            {"id": "a", "type": "text", "x": 0, "y": 0, "width": 1, "height": 1},
            {"id": "a", "type": "text", "x": 0, "y": 0, "width": 1, "height": 1},
        ], "edges": []},
        "not a board",
    ],
)
def test_invalid_boards_are_refused(tmp_path: Path, doc: object) -> None:
    vault = NotesVault(tmp_path / "Notes")
    with pytest.raises(NotesError):
        canvas.write_canvas(vault, "Bad", doc, expected_mtime=None)
    assert canvas.list_canvases(vault) == []


def test_paths_stay_inside_the_notebook_and_trash_is_recoverable(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    for bad in ("../escape", ".hidden/x", ""):
        with pytest.raises(NotesError):
            canvas.write_canvas(vault, bad, _board(), expected_mtime=None)
    canvas.write_canvas(vault, "Plan", _board(), expected_mtime=None)
    trashed = canvas.trash_canvas(vault, "Plan.canvas")
    assert trashed.startswith(".trash/")
    assert (vault.root / trashed).is_file()
    assert canvas.list_canvases(vault) == []
