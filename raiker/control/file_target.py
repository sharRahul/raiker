"""Which file a Build request means, before it runs.

A repository, the project a conversation is filed in and the workspace can each
hold a ``README.md``. This says which one the selected repository's is, where an
edit there would land, and which others share the name, so a wrong folder is
seen before a turn rather than in its diff.

It reads names only, never content, and only inside the folders the project's
own path rules already allow.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from pathlib import Path, PurePosixPath
from typing import Any

#: Folders that hold no file an owner means by name.
_SKIPPED = frozenset({".git", ".raiker", ".venv", "node_modules", "__pycache__", "dist", "build", "target"})
#: How many entries a search for a similar path may look at.
MAX_SCANNED = 20_000
MAX_SUGGESTIONS = 3


def _inside(root: Path, path: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def _clean(path: str) -> PurePosixPath | None:
    """A relative path that stays where it starts, or ``None``."""
    text = path.strip().replace("\\", "/")
    candidate = PurePosixPath(text)
    if not text or candidate.is_absolute() or ".." in candidate.parts or ":" in candidate.parts[0]:
        return None
    return candidate


def _is_file(root: Path, relative: PurePosixPath) -> bool:
    path = root / relative
    return _inside(root, path) and path.is_file()


def resolve(
    workspace_root: str | Path, repository: str, requested: str, project_folder: Path | None = None
) -> dict[str, Any]:
    """*requested* in the selected *repository* (a workspace-relative folder)."""
    root = Path(workspace_root).resolve()
    repo = PurePosixPath(repository or ".")
    answer: dict[str, Any] = {"requested": requested, "path": None, "exists": False, "others": []}
    relative = _clean(requested)
    if relative is None:
        return answer
    inside = relative if repo != PurePosixPath(".") and relative.is_relative_to(repo) else repo / relative
    answer["path"] = inside.as_posix()
    answer["exists"] = _is_file(root, inside)
    others: list[dict[str, str]] = []
    if project_folder is not None and _is_file(project_folder, relative):
        same = (project_folder / relative).resolve() == (root / inside).resolve()
        if not same:
            others.append({"where": "project", "path": (project_folder / relative).as_posix()})
    if inside != relative and _is_file(root, relative):
        others.append({"where": "workspace", "path": relative.as_posix()})
    answer["others"] = others
    return answer


def outside_repository(repository: str, paths: Iterable[str]) -> list[str]:
    """The *paths* an edit would change that are not in *repository*."""
    repo = PurePosixPath(repository or ".")
    if repo == PurePosixPath("."):
        return []
    found = []
    for path in paths:
        relative = _clean(path)
        if path and (relative is None or not relative.is_relative_to(repo)):
            found.append(path)
    return found


def suggest(workspace_root: str | Path, repository: str, missing: str) -> list[str]:
    """Files in *repository* with the missing path's name, closest folder first."""
    root = Path(workspace_root).resolve()
    base = root / (repository or ".")
    name = PurePosixPath(missing.replace("\\", "/")).name.lower()
    if not name or not _inside(root, base) or not base.is_dir():
        return []
    wanted = {part.lower() for part in PurePosixPath(missing.replace("\\", "/")).parts[:-1]}
    found: list[tuple[int, int, str]] = []
    scanned = 0
    for folder, folders, files in os.walk(base):
        folders[:] = sorted(item for item in folders if item not in _SKIPPED)
        for item in files:
            scanned += 1
            if item.lower() == name:
                path = (Path(folder) / item).relative_to(root)
                shared = len(wanted & {part.lower() for part in path.parts[:-1]})
                found.append((-shared, len(path.parts), path.as_posix()))
        if scanned > MAX_SCANNED:
            break
    return [path for _shared, _depth, path in sorted(found) if path != missing][:MAX_SUGGESTIONS]
