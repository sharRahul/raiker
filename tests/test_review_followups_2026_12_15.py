"""Regression tests for the 2026-12-15 end-to-end review follow-ups."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from raiker.notes import canvas
from raiker.notes.vault import NotesError, NotesVault
from raiker.storage.sqlite import SQLiteStore


def _redirect(link: Path, target: Path) -> None:
    """A directory link, or on Windows without that right, a junction."""
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if sys.platform != "win32":
            pytest.skip("this host cannot make a directory link")
        import _winapi

        try:
            _winapi.CreateJunction(str(target), str(link))
        except OSError:
            pytest.skip("this host can make neither a directory link nor a junction")


def test_an_edge_cannot_end_on_another_edge() -> None:
    node = {"id": "n1", "type": "text", "text": "", "x": 0, "y": 0, "width": 10, "height": 10}
    edges = [{"id": "e1", "fromNode": "n1", "toNode": "n1"}, {"id": "e2", "fromNode": "n1", "toNode": "e1"}]
    with pytest.raises(NotesError, match="edge_end"):
        canvas.validate({"nodes": [node], "edges": edges})


def test_list_turns_keeps_the_newest_window_in_order(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_long", str(tmp_path))
    for index in range(6):
        store.insert_turn("sess_long", f"turn_{index}", f"q{index}")
    assert [row["turn_id"] for row in store.list_turns("sess_long", limit=3)] == ["turn_3", "turn_4", "turn_5"]


def test_a_redirected_trash_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "Notes"
    outside = tmp_path / "outside"
    outside.mkdir()
    vault = NotesVault(root)
    vault.create("A.md", "a")
    _redirect(root / ".trash", outside)
    with pytest.raises(NotesError, match="outside_vault"):
        vault.delete("A.md")
    assert (root / "A.md").is_file() and not any(outside.iterdir())


def test_a_daily_template_outside_the_vault_is_not_read(tmp_path: Path) -> None:
    root = tmp_path / "Notes"
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "Daily.md").write_text("private", encoding="utf-8")
    vault = NotesVault(root)
    _redirect(root / "Templates", secret)
    assert vault.read_template("Templates/Daily.md") is None


def test_rename_lists_backlinks_it_could_not_rewrite(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = NotesVault(tmp_path / "Notes")
    vault.create("Old.md", "x")
    vault.create("Ref.md", "see [[Old]]")
    real = vault.write

    def refuse(relative: str, content: str, *, expected_mtime: float | None) -> object:
        if relative == "Ref.md":
            raise NotesError("note_changed_elsewhere")
        return real(relative, content, expected_mtime=expected_mtime)

    monkeypatch.setattr(vault, "write", refuse)
    moved = vault.rename("Old.md", "New.md")
    assert moved["path"] == "New.md" and moved["links_failed"] == ["Ref.md"]
    assert "[[Old]]" in (tmp_path / "Notes" / "Ref.md").read_text(encoding="utf-8")

    # Retry, once the note is writable again: the dangling link is rewritten.
    monkeypatch.setattr(vault, "write", real)
    again = vault.relink("Old.md", "New.md", moved["links_failed"])
    assert again["links_updated"] == 1 and again["links_failed"] == []
    assert (tmp_path / "Notes" / "Ref.md").read_text(encoding="utf-8") == "see [[New]]"


def test_relink_leaves_a_link_that_now_resolves_to_another_note(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    vault.create("New.md", "x")
    vault.create("Old.md", "a different note that took the old name")
    vault.create("Ref.md", "see [[Old]] and `[[Old]]`")
    again = vault.relink("Old.md", "New.md", ["Ref.md"])
    assert again["links_updated"] == 0
    assert (tmp_path / "Notes" / "Ref.md").read_text(encoding="utf-8") == "see [[Old]] and `[[Old]]`"


def test_a_node_type_that_is_not_a_string_is_a_typed_refusal() -> None:
    node = {"id": "n1", "type": ["text"], "x": 0, "y": 0, "width": 10, "height": 10}
    with pytest.raises(NotesError, match="node_type"):
        canvas.validate({"nodes": [node], "edges": []})


def test_rename_leaves_link_shaped_code_alone(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    vault.create("Old.md", "x")
    vault.create("Ref.md", "see [[Old]] and `[[Old]]`\n\n```\n[[Old]]\n```\n")
    vault.rename("Old.md", "New.md")
    assert vault.read("Ref.md")["content"] == "see [[New]] and `[[Old]]`\n\n```\n[[Old]]\n```\n"


def test_agent_write_refuses_the_memory_folder_in_any_case(tmp_path: Path) -> None:
    from raiker.memory.vault import MEMORY_FOLDER

    vault = NotesVault(tmp_path / "Notes")
    (tmp_path / "Notes" / MEMORY_FOLDER).mkdir(parents=True)
    for name in (MEMORY_FOLDER, MEMORY_FOLDER.lower(), MEMORY_FOLDER.upper()):
        with pytest.raises(NotesError, match="note_in_memory_folder"):
            vault.agent_write(f"{name}/x.md", "x", mode="create", expected_sha256=None)
