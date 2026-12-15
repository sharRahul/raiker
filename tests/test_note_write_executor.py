"""NOTES_PLAN — the agent's note writes: version-checked, reversible, outside memory."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from raiker.notes.vault import NotesError, NotesVault, note_sha256
from raiker.runtime.executors.tier1_notes import NoteWriteExecutor
from tests.factories import governed_action, human


class _Store:
    def __init__(self, root: Path) -> None:
        self.root = root

    def memory_vault_path(self, _owner: str) -> str:
        return str(self.root)


def _run(tmp_path: Path, **arguments: Any) -> Any:
    owner = human(role_ids=("owner",))
    action = governed_action("note_write_execution", principal_id=owner.principal_id, risk_level="medium",
                             arguments=arguments)
    return NoteWriteExecutor(tmp_path, _Store(tmp_path / "Notes")).execute(action, owner)  # type: ignore[arg-type]


def test_create_never_overwrites(tmp_path: Path) -> None:
    made = _run(tmp_path, note="Ideas/Tea", content="# Tea\n")
    assert made.ok and made.artifacts["path"] == "Ideas/Tea.md"
    assert made.artifacts["receipt"]["href"] == "#/notes?note=Ideas%2FTea.md"
    again = _run(tmp_path, note="Ideas/Tea.md", content="other")
    assert not again.ok and again.reason_code == "note_exists"
    assert (tmp_path / "Notes" / "Ideas" / "Tea.md").read_text(encoding="utf-8") == "# Tea\n"


def test_append_adds_after_existing_text(tmp_path: Path) -> None:
    NotesVault(tmp_path / "Notes").create("Log.md", "first")
    done = _run(tmp_path, note="Log", content="second\n", mode="append")
    assert done.ok
    assert (tmp_path / "Notes" / "Log.md").read_text(encoding="utf-8") == "first\nsecond\n"


def test_replace_needs_the_read_version_and_keeps_the_old_text(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path / "Notes")
    vault.create("Plan.md", "old plan")
    stale = _run(tmp_path, note="Plan.md", content="new", mode="replace", expected_sha256=note_sha256("other"))
    assert not stale.ok and stale.reason_code == "note_changed_elsewhere"
    missing = _run(tmp_path, note="Plan.md", content="new", mode="replace")
    assert not missing.ok
    done = _run(tmp_path, note="Plan.md", content="new plan", mode="replace", expected_sha256=note_sha256("old plan"))
    assert done.ok and done.artifacts["previous_version"].startswith(".trash/")
    assert (tmp_path / "Notes" / "Plan.md").read_text(encoding="utf-8") == "new plan"
    assert (tmp_path / "Notes" / done.artifacts["previous_version"]).read_text(encoding="utf-8") == "old plan"
    assert "old plan" not in str(done.artifacts)


@pytest.mark.parametrize("note", ["Raiker Memory/Me.md", "../escape.md", ".obsidian/app.json"])
def test_memory_folder_and_paths_outside_the_notebook_are_refused(tmp_path: Path, note: str) -> None:
    result = _run(tmp_path, note=note, content="x")
    assert not result.ok
    assert not (tmp_path / "escape.md").exists()


def test_vault_rejects_an_unknown_mode(tmp_path: Path) -> None:
    with pytest.raises(NotesError):
        NotesVault(tmp_path / "Notes").agent_write("A.md", "x", mode="delete", expected_sha256=None)


def test_a_refused_replace_leaves_no_trash_copy(tmp_path: Path, monkeypatch: Any) -> None:
    """A replace that loses a race to an outside edit is refused and writes nothing to .trash."""
    vault = NotesVault(tmp_path / "Notes")
    vault.create("Plan.md", "old")
    note = tmp_path / "Notes" / "Plan.md"
    real = vault._temporary

    def edited_elsewhere(path: Path, content: str) -> Path:
        stat = note.stat()
        os.utime(note, (stat.st_atime, stat.st_mtime + 5))
        return real(path, content)

    monkeypatch.setattr(vault, "_temporary", edited_elsewhere)
    with pytest.raises(NotesError, match="note_changed_elsewhere"):
        vault.agent_write("Plan.md", "new", mode="replace", expected_sha256=note_sha256("old"))
    assert note.read_text(encoding="utf-8") == "old"
    assert not (tmp_path / "Notes" / ".trash").exists()
