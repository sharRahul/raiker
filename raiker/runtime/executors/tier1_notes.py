"""Executor for ``note_write_execution`` — the agent writing in the owner's notes.

NOTES_PLAN, owner decision 2026-12-14: agent note edits get their own
capability and Permissions row (*Write in your notes*, decision mode ``ask``),
kept apart from the owner's own low-approval editing and from linked memory.

What makes approving one safe to carry out:

* **The notebook is the owner's.** The vault root is the approving owner's
  Notes folder; paths are validated by :class:`NotesVault` and cannot leave it.
* **Nothing is lost.** ``create`` never overwrites, ``append`` only adds, and
  ``replace`` needs the SHA-256 of the text the agent read — a note changed
  since is a typed conflict — and moves the old text to ``.trash`` first.
* **Memory stays separate.** ``Raiker Memory/`` is refused; memory writes have
  their own capability and approvals.

The relay re-applies the gate, the decision mode and policy at execution time.
Artifacts are the path, mode, new version and where the old text went — never
the note's content.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from raiker.runtime.executors.base import ExecutionResult

if TYPE_CHECKING:
    from raiker.runtime.authority.models import Principal
    from raiker.runtime.authority.router import GovernedAction
    from raiker.storage.sqlite import SQLiteStore

NOTE_WRITE_CAPABILITY = "note_write_execution"
_MODES = ("create", "append", "replace")


def _failed(action_id: str, reason_code: str, summary: str) -> ExecutionResult:
    return ExecutionResult(
        ok=False, capability=NOTE_WRITE_CAPABILITY, action_id=action_id,
        reason_code=reason_code, summary=summary, artifacts={},
    )


class NoteWriteExecutor:
    capability = NOTE_WRITE_CAPABILITY

    def __init__(self, workspace_root: str | Path, store: SQLiteStore) -> None:
        self._workspace_root = Path(workspace_root).resolve()
        self._store = store

    def execute(self, action: GovernedAction, principal: Principal) -> ExecutionResult:
        from raiker.notes.vault import NotesError, NotesVault

        args = action.arguments
        note = args.get("note")
        content = args.get("content")
        mode = str(args.get("mode") or "create").strip().lower()
        if not isinstance(note, str) or not note.strip():
            return _failed(action.action_id, "missing_argument:note", "The note was not written: no note was named.")
        if not isinstance(content, str):
            return _failed(action.action_id, "missing_argument:content", "The note was not written: no text was given.")
        if mode not in _MODES:
            return _failed(action.action_id, "note_write_mode_invalid", "The note was not written: unknown mode.")
        chosen = self._store.memory_vault_path(principal.principal_id)
        root = Path(chosen) if chosen else self._workspace_root / "Notes"
        root.mkdir(parents=True, exist_ok=True)
        vault = NotesVault(root)
        relative = note.strip().replace("\\", "/")
        if not relative.lower().endswith(".md"):
            relative = (vault.resolve(relative) if mode != "create" else None) or f"{relative}.md"
        expected = args.get("expected_sha256")
        try:
            result = vault.agent_write(
                relative, content, mode=mode, expected_sha256=expected if isinstance(expected, str) else None,
            )
        except NotesError as exc:
            return _failed(action.action_id, str(exc), "The note was not written; nothing changed.")
        return ExecutionResult(
            ok=True,
            capability=self.capability,
            action_id=action.action_id,
            summary=f"Note {result['path']} {'created' if mode == 'create' else 'updated'}.",
            artifacts={
                "path": result["path"],
                "mode": mode,
                "sha256": result["sha256"],
                "previous_version": result["previous_version"],
                "receipt": {
                    "kind": "note_write",
                    "title": result["path"],
                    "href": f"#/notes?note={quote(result['path'], safe='')}",
                    "label": "Open in Notes",
                },
            },
        )
