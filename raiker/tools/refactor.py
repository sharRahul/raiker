# SPDX-License-Identifier: Apache-2.0
"""Rename an identifier across the workspace as a reviewable patch.

``rename_symbol`` writes nothing. It returns one multi-file unified patch and
every changed line, and the change itself goes through ``apply_patch``, so it
gets the same approval, checkpoint and all-or-nothing write as any other patch.
The rename is textual and whole-word, so it also changes matching words in
strings and comments; the changed lines are listed for the model to check.
"""

from __future__ import annotations

import difflib
import fnmatch
import re
from pathlib import Path
from typing import Any

from raiker.tools import filesystem as fs

IDENTIFIER = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
#: Folders a rename never touches: dependencies, build output and VCS data.
SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        "dist",
        "build",
        ".mypy_cache",
    }
)
MAX_FILES = 200
MAX_PATCH_CHARS = 400_000
MAX_LISTED_LINES = 200


def _files(root: Path, base: Path, authority: Any) -> list[Path]:
    io = fs._io
    if io.is_file(base, authority):
        return [base]
    if io.copy_root(base, authority) is not None:
        files = list(io.walk(base, authority))
    else:
        files = [p for p in base.rglob("*") if p.is_file()]
    if io.is_dir(base, authority):
        from raiker.execution.task_tree import overlay_files

        files = overlay_files(authority, base, files)
    return [
        f
        for f in sorted(files)
        if not any(part in SKIP_DIRS for part in f.relative_to(root).parts[:-1])
    ]


def rename_symbol(
    workspace_root: str | Path,
    old_name: str,
    new_name: str,
    path: str | Path = ".",
    *,
    include: str = "*",
    authority: Any = None,
) -> dict[str, Any]:
    old_name, new_name = str(old_name).strip(), str(new_name).strip()
    if not IDENTIFIER.match(old_name) or not IDENTIFIER.match(new_name):
        return fs._failure("not_an_identifier", old_name=old_name, new_name=new_name)
    if old_name == new_name:
        return fs._failure("same_name")
    root = Path(workspace_root).resolve()
    base = fs.resolve_workspace_path(root, path, authority=authority)
    if not fs._io.exists(base, authority):
        return fs._failure("not_found", path=str(path))
    word = re.compile(rf"(?<![A-Za-z0-9_$]){re.escape(old_name)}(?![A-Za-z0-9_$])")
    patches: list[str] = []
    lines_changed: list[dict[str, Any]] = []
    occurrences = 0
    clash: list[str] = []
    for file_path in _files(root, base, authority):
        if not fnmatch.fnmatch(file_path.name, include or "*"):
            continue
        try:
            data = fs._io.read_bytes(file_path, authority)
        except (OSError, fs.FilesystemSafetyError):
            continue
        if fs._is_binary_bytes(data):
            continue
        try:
            before = data.decode("utf-8")
        except UnicodeDecodeError:
            continue
        hits = len(word.findall(before))
        if not hits:
            continue
        if len(patches) >= MAX_FILES:
            return fs._failure(
                "too_many_files", limit=MAX_FILES, hint="Narrow it with path or include."
            )
        relative = file_path.relative_to(root).as_posix()
        if re.search(rf"(?<![A-Za-z0-9_$]){re.escape(new_name)}(?![A-Za-z0-9_$])", before):
            clash.append(relative)
        after = word.sub(new_name, before)
        occurrences += hits
        old_lines = before.splitlines(keepends=True)
        new_lines = after.splitlines(keepends=True)
        patches.append(
            "".join(
                difflib.unified_diff(old_lines, new_lines, f"a/{relative}", f"b/{relative}", n=1)
            )
        )
        for number, (old, new) in enumerate(zip(old_lines, new_lines, strict=False), 1):
            if old != new and len(lines_changed) < MAX_LISTED_LINES:
                lines_changed.append(
                    {"path": relative, "line": number, "text": new.rstrip("\n")[:300]}
                )
    if not patches:
        return fs._failure("no_occurrences", old_name=old_name)
    patch = "".join(p if p.endswith("\n") else p + "\n" for p in patches)
    if len(patch) > MAX_PATCH_CHARS:
        return fs._failure(
            "patch_too_large", limit=MAX_PATCH_CHARS, hint="Narrow it with path or include."
        )
    result: dict[str, Any] = {
        "status": "success",
        "old_name": old_name,
        "new_name": new_name,
        "files": len(patches),
        "occurrences": occurrences,
        "changed_lines": lines_changed,
        "patch": patch,
        "next": "Check changed_lines, then call apply_patch with this patch and no path to make the change.",
    }
    if clash:
        # The new name already appears there: the rename may merge two things.
        result["warning"] = {"new_name_already_used_in": clash[:20]}
    return result
