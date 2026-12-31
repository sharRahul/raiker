"""One file name, several folders: Build says which file it means before a turn."""

from __future__ import annotations

from pathlib import Path

import pytest

from raiker.control import file_target


def _two_readmes(root: Path) -> Path:
    project = root / "projects" / "notes"
    for folder in (root / "app" / "docs", project):
        folder.mkdir(parents=True)
    (root / "app" / "README.md").write_text("repository")
    (root / "app" / "docs" / "guide.md").write_text("guide")
    (project / "README.md").write_text("project")
    return project


def test_the_selected_repositorys_file_wins_and_the_other_is_named(tmp_path: Path) -> None:
    project = _two_readmes(tmp_path)
    found = file_target.resolve(tmp_path, "app", "README.md", project)
    assert (found["path"], found["exists"]) == ("app/README.md", True)
    assert found["others"] == [{"where": "project", "path": (project / "README.md").as_posix()}]
    assert file_target.resolve(tmp_path, "app", "app/README.md")["path"] == "app/README.md"


def test_a_path_that_leaves_the_repository_names_no_file(tmp_path: Path) -> None:
    _two_readmes(tmp_path)
    for path in ("../README.md", "/etc/hosts", "C:/x.txt", ""):
        assert file_target.resolve(tmp_path, "app", path)["path"] is None
    try:
        (tmp_path / "app" / "link.md").symlink_to(tmp_path.parent)
    except OSError:
        pytest.skip("this account may not create symlinks")
    assert file_target.resolve(tmp_path, "app", "link.md")["exists"] is False


def test_an_edit_outside_the_repository_is_named() -> None:
    assert file_target.outside_repository("app", ["app/a.py", "README.md", "app-two/b.py"]) == [
        "README.md", "app-two/b.py",
    ]
    assert file_target.outside_repository(".", ["README.md"]) == []


def test_a_missing_path_is_corrected_from_the_repository_only(tmp_path: Path) -> None:
    _two_readmes(tmp_path)
    (tmp_path / "app" / "node_modules").mkdir()
    (tmp_path / "app" / "node_modules" / "guide.md").write_text("no")
    assert file_target.suggest(tmp_path, "app", "guide.md") == ["app/docs/guide.md"]
    assert file_target.suggest(tmp_path, "app", "absent.md") == []
    assert file_target.suggest(tmp_path, "../", "README.md") == []
