"""Notes writes cannot overwrite each other (review 05 §2)."""

from __future__ import annotations

import os
import threading
from pathlib import Path

import pytest

from raiker.notes import vault as vault_module
from raiker.notes.vault import NotesError, NotesVault


def test_restore_refuses_a_note_created_in_the_gap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    vault = NotesVault(tmp_path)
    vault.create("Plan.md", "old plan")
    trashed = vault.delete("Plan.md")

    # A create lands between whatever checks restore makes and its move.
    real_link = os.link

    def link_after_a_create(source: os.PathLike[str], target: os.PathLike[str]) -> None:
        if str(target).endswith("Plan.md") and not Path(target).exists():
            Path(target).write_text("written meanwhile", encoding="utf-8")
        real_link(source, target)

    monkeypatch.setattr(vault_module.os, "link", link_after_a_create)
    with pytest.raises(NotesError, match="note_exists"):
        vault.restore(trashed, "Plan.md")
    assert (tmp_path / "Plan.md").read_text(encoding="utf-8") == "written meanwhile"
    assert (tmp_path / trashed).exists(), "the trashed copy is still there to restore elsewhere"


def test_two_saves_against_one_revision_land_once(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path)
    revision = vault.create("Draft.md", "v0")["mtime"]
    barrier = threading.Barrier(2)
    outcomes: list[str] = []

    def save(text: str) -> None:
        barrier.wait()
        try:
            vault.write("Draft.md", text, expected_mtime=revision)
            outcomes.append(text)
        except NotesError as exc:
            outcomes.append(str(exc))

    threads = [threading.Thread(target=save, args=(t,)) for t in ("first", "second")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    winners = [o for o in outcomes if o in ("first", "second")]
    assert len(winners) == 1 and outcomes.count("note_changed_elsewhere") == 1
    assert (tmp_path / "Draft.md").read_text(encoding="utf-8") == winners[0]


def test_writes_leave_no_temporary_files(tmp_path: Path) -> None:
    vault = NotesVault(tmp_path)
    vault.create("A.md", "a")
    with pytest.raises(NotesError):
        vault.create("A.md", "again")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["A.md"]
