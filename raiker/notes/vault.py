"""The notes vault: a folder of Markdown, with Obsidian's links and Raiker's care.

Obsidian's model, kept: a vault is a plain folder; a note is a ``.md`` file; a
link names a note by its name and resolves case-insensitively to the shortest
path; renaming a note rewrites every link to it; a deleted note goes to the
vault's ``.trash``; backlinks are linked mentions plus unlinked mentions (the
note's name or an alias in plain words); the graph is notes and links; a daily
note is ``YYYY-MM-DD``; search understands ``file:``, ``path:``, ``tag:``,
``line:``, ``task:``, ``[property:value]``, quotes and ``-exclusion``.

What Raiker adds:

* **Safe by construction.** Every path is resolved inside the vault — no
  ``..``, no absolute paths, no link leaving it — and only Markdown is written.
* **No lost work.** A save names the version it edited (``expected_mtime``);
  a note changed underneath (by Obsidian, another agent, a sync) is refused
  as a conflict instead of overwritten.
* **One step to link.** An unlinked mention becomes a link on its own line,
  without opening the other note.
* **Raiker can read it.** The same index answers the agent's ``note_search``
  and ``note_read`` tools, so a question in Chat can be answered from notes.
"""

from __future__ import annotations

import hashlib
import os
import re
import threading
import uuid
from collections import deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from raiker.notes.parse import ParsedNote, parse_note, sub_outside_code

TRASH = ".trash"
MAX_NOTE_BYTES = 2_000_000
_WIKILINK_BODY = re.compile(r"(!?)\[\[([^\[\]\n]+?)\]\]")


def _move_no_replace(source: Path, target: Path) -> None:
    """Move ``source`` to ``target`` only if ``target`` does not exist, atomically.

    A check-then-replace lets a note created between the two steps be
    overwritten (review 05 §2). A hard link fails with ``FileExistsError``
    when the name is taken, in one filesystem operation, on NTFS and POSIX
    alike; the source name is then removed. Where links are not supported,
    Windows ``rename`` is itself no-replace; elsewhere the move is refused
    rather than risk an overwrite.
    """
    try:
        os.link(source, target)
    except FileExistsError as exc:
        raise NotesError("note_exists") from exc
    except OSError:
        if os.name != "nt":
            raise
        try:
            os.rename(source, target)
        except FileExistsError as exc:
            raise NotesError("note_exists") from exc
        return
    source.unlink()



def note_sha256(content: str) -> str:
    """The version token an agent must name to replace a note's text."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()

class NotesError(ValueError):
    """A refused notes operation, with a stable reason code."""


@dataclass(frozen=True)
class NoteFile:
    path: str
    name: str
    mtime: float
    size: int


def _norm(name: str) -> str:
    return name.strip().lower()


_note_writes = threading.RLock()


def _note_text(content: str) -> str:
    """Match reads in universal-newline mode."""
    return content.replace("\r\n", "\n").replace("\r", "\n")


class NotesVault:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self._cache: dict[str, tuple[float, ParsedNote]] = {}
        #: Raiker's own writes: check-and-commit is one step.
        self._lock = _note_writes

    # ── paths ──────────────────────────────────────────────────────────────
    def resolve_path(self, relative: str, *, must_exist: bool = False) -> Path:
        cleaned = relative.replace("\\", "/").strip().lstrip("/")
        if not cleaned or cleaned.startswith(".") or "/." in cleaned or ".." in cleaned.split("/"):
            raise NotesError("note_path_invalid")
        if not cleaned.lower().endswith(".md"):
            cleaned += ".md"
        path = (self.root / cleaned).resolve()
        if self.root not in path.parents:
            raise NotesError("note_path_outside_vault")
        if must_exist and not path.is_file():
            raise NotesError("note_not_found")
        return path

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def trash_path(self, relative: str = "") -> Path:
        """A path inside the vault's ``.trash``, refused when ``.trash`` (or a
        folder under it) is redirected out of the vault by a link or junction."""
        trash_root = self.root / TRASH
        if trash_root.is_symlink() or (trash_root.exists() and trash_root.resolve() != trash_root):
            raise NotesError("note_path_outside_vault")
        target = trash_root / relative if relative else trash_root
        resolved = target.resolve()
        if resolved != trash_root and trash_root not in resolved.parents:
            raise NotesError("note_path_outside_vault")
        return target

    def read_template(self, relative: str) -> str | None:
        """A template note's text, through the same containment as any note; None when absent."""
        try:
            path = self.resolve_path(relative)
        except NotesError:
            return None
        return path.read_text(encoding="utf-8") if path.is_file() else None

    # ── listing and reading ────────────────────────────────────────────────
    def walk(self, suffix: str) -> Iterator[tuple[Path, os.stat_result]]:
        """Every visible file ending in ``suffix``, with its stat, in a stable order.

        Hidden names are skipped, and a link that leads out of the vault is
        never followed. Notes and canvases are both listed through this.
        """
        for directory, folders, names in os.walk(self.root):
            folders[:] = sorted(folder for folder in folders if not folder.startswith("."))
            for name in sorted(names):
                if name.startswith(".") or not name.lower().endswith(suffix):
                    continue
                path = Path(directory) / name
                try:
                    if (path.is_symlink() and not path.resolve().is_relative_to(self.root)) or not path.is_file():
                        continue
                    stat = path.stat()
                except (FileNotFoundError, RuntimeError):
                    continue
                yield path, stat

    def files(self) -> list[NoteFile]:
        return [
            NoteFile(self.relative(path), path.stem, stat.st_mtime, stat.st_size)
            for path, stat in self.walk(".md")
        ]

    def parsed(self, relative: str) -> ParsedNote:
        path = self.resolve_path(relative, must_exist=True)
        try:
            mtime = path.stat().st_mtime
        except FileNotFoundError as error:
            raise NotesError("note_not_found") from error
        cached = self._cache.get(relative)
        if cached and cached[0] == mtime:
            return cached[1]
        content, mtime = self._snapshot(path)
        note = parse_note(content)
        self._cache[relative] = (mtime, note)
        return note

    def read(self, relative: str) -> dict[str, Any]:
        path = self.resolve_path(relative, must_exist=True)
        content, mtime = self._snapshot(path)
        return self._view(path, content, mtime)

    def _snapshot(self, path: Path) -> tuple[str, float]:
        try:
            with path.open(encoding="utf-8", errors="replace") as file:
                before = os.fstat(file.fileno())
                content = file.read()
                after = os.fstat(file.fileno())
        except FileNotFoundError as error:
            raise NotesError("note_not_found") from error
        if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
            raise NotesError("note_changed_elsewhere")
        return content, after.st_mtime

    def _view(self, path: Path, content: str, mtime: float) -> dict[str, Any]:
        relative = self.relative(path)
        note = parse_note(content)
        return {
            "path": relative,
            "name": path.stem,
            "content": content,
            "mtime": mtime,
            "properties": note.properties,
            "tags": note.tags,
            "aliases": note.aliases,
            "headings": [{"level": level, "text": text, "line": line} for level, text, line in note.headings],
            "tasks": [{"text": task.text, "done": task.done, "line": task.line} for task in note.tasks],
            "links": [self._link_view(relative, link) for link in note.links],
        }

    # ── writing ────────────────────────────────────────────────────────────
    def write(self, relative: str, content: str, *, expected_mtime: float | None) -> dict[str, Any]:
        if len(content.encode("utf-8")) > MAX_NOTE_BYTES:
            raise NotesError("note_too_large")
        path = self.resolve_path(relative)
        temporary = self._temporary(path, content)
        try:
            mtime = temporary.stat().st_mtime
            # The revision check and the commit are one step for Raiker's own
            # writes, so two saves against the same revision cannot both land:
            # the second sees the first's mtime and gets a typed conflict.
            with self._lock:
                if path.exists():
                    if path.stat().st_mtime != expected_mtime:
                        raise NotesError("note_changed_elsewhere")
                    if mtime == expected_mtime:
                        os.utime(temporary, (mtime, mtime + 0.001))
                        mtime = temporary.stat().st_mtime
                    temporary.replace(path)
                elif expected_mtime is not None:
                    raise NotesError("note_not_found")
                else:
                    _move_no_replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        self._cache.pop(self.relative(path), None)
        return self._view(path, _note_text(content), mtime)

    def create(self, relative: str, content: str = "") -> dict[str, Any]:
        try:
            return self.write(relative, content, expected_mtime=None)
        except NotesError as error:
            if str(error) == "note_changed_elsewhere":
                raise NotesError("note_exists") from error
            raise

    def _temporary(self, path: Path, content: str) -> Path:
        """The note's text in a temporary file of its own, beside its destination.

        Unique per write: a shared name let two writes move each other's file.
        """
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(content, encoding="utf-8", newline="\n")
        return temporary

    def delete(self, relative: str) -> str:
        """Move to the vault's ``.trash``, as Obsidian does; returns where it went."""
        path = self.resolve_path(relative, must_exist=True)
        trash = self.trash_path(self.relative(path))
        with self._lock:
            if not path.is_file():
                raise NotesError("note_not_found")
            if trash.exists():
                trash = trash.with_name(f"{trash.stem} {uuid.uuid4().hex}{trash.suffix}")
            trash.parent.mkdir(parents=True, exist_ok=True)
            self.trash_path(trash.relative_to(self.root / TRASH).as_posix())
            _move_no_replace(path, trash)
        self._cache.pop(relative, None)
        return trash.relative_to(self.root).as_posix()

    def restore(self, trashed: str, relative: str) -> str:
        """Put a note :meth:`delete` moved to ``.trash`` back at ``relative``.

        ``trashed`` must name a file inside the vault's trash; the destination is
        validated like any note path and must be free, so a restore never
        overwrites a note created since.
        """
        cleaned = trashed.replace("\\", "/").strip().lstrip("/")
        prefix = f"{TRASH}/"
        if not cleaned.startswith(prefix) or ".." in cleaned.split("/"):
            raise NotesError("note_path_invalid")
        trash_root = self.trash_path()
        source = (self.root / cleaned).resolve()
        if trash_root not in source.parents or not source.is_file():
            raise NotesError("note_not_found")
        target = self.resolve_path(relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if not source.is_file():
                raise NotesError("note_not_found")
            _move_no_replace(source, target)
        restored = self.relative(target)
        self._cache.pop(restored, None)
        return restored

    def rename(self, old: str, new: str) -> dict[str, Any]:
        """Rename a note and rewrite every link to it, keeping headings, blocks and aliases."""
        source = self.resolve_path(old, must_exist=True)
        target = self.resolve_path(new)
        if target.exists():
            raise NotesError("note_exists")
        old_rel, new_rel = self.relative(source), self.relative(target)
        referrers = [item for item in self.backlinks(old_rel)["linked"]]
        # Which link targets meant the old note, decided before the file moves.
        before: dict[tuple[str, str], bool] = {}
        for referrer in {item["path"] for item in referrers}:
            for link in self.parsed(referrer).links:
                before[(referrer, _norm(link.target))] = (
                    self.resolve(link.target, from_path=referrer) == old_rel
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if not source.is_file():
                raise NotesError("note_not_found")
            _move_no_replace(source, target)
        self._cache.pop(old_rel, None)
        replacement = self._link_name(new_rel)
        updated, failed = self._relink(
            sorted({item["path"] for item in referrers}),
            replacement,
            lambda head, referrer: before.get((referrer, _norm(head)), False),
            moved=(old_rel, new_rel),
        )
        return {**self.read(new_rel), "links_updated": updated, "links_failed": failed}

    def relink(self, old: str, new: str, referrers: list[str]) -> dict[str, Any]:
        """Retry the links a rename could not rewrite.

        After the move, a link that meant the old note names it and resolves to
        no note at all; only those are rewritten. A link that now resolves (a
        new note took the old name since) is left alone.
        """
        old_rel = self.relative(self.resolve_path(old))
        new_rel = self.relative(self.resolve_path(new, must_exist=True))
        old_path, old_name = _norm(old_rel[:-3]), _norm(Path(old_rel).stem)

        def meant(head: str, referrer: str) -> bool:
            cleaned = _norm(head.replace("\\", "/").strip().removesuffix(".md"))
            names_old = cleaned in (old_path, old_name)
            return names_old and self.resolve(head, from_path=referrer) is None

        updated, failed = self._relink(sorted(set(referrers)), self._link_name(new_rel), meant)
        return {**self.read(new_rel), "links_updated": updated, "links_failed": failed}

    def _link_name(self, rel: str) -> str:
        """Link by name when the name is unique, by path otherwise."""
        name = Path(rel).stem
        unique = sum(1 for item in self.files() if _norm(item.name) == _norm(name)) == 1
        return name if unique else rel[:-3]

    def _relink(
        self,
        referrers: list[str],
        replacement: str,
        meant: Callable[[str, str], bool],
        *,
        moved: tuple[str, str] | None = None,
    ) -> tuple[int, list[str]]:
        """Rewrite each referrer's links that ``meant`` the moved note.

        A backlink that cannot be rewritten (edited elsewhere, gone, unreadable)
        does not undo the move; it is returned in the failed list so the caller
        can say which notes still need it, and offer to retry.
        """
        updated = 0
        failed: list[str] = []
        for referrer in referrers:
            try:
                current = moved[1] if moved and referrer == moved[0] else referrer
                path = self.resolve_path(current, must_exist=True)
                text, mtime = self._snapshot(path)
            except (NotesError, OSError, UnicodeDecodeError):
                failed.append(referrer)
                continue

            def relink(match: re.Match[str], referrer: str = referrer) -> str:
                head, anchor = _split_target(match.group(2))
                if meant(head, referrer):
                    return f"{match.group(1)}[[{replacement}{anchor}]]"
                return match.group(0)

            # Link-shaped text in code is an example, not a link: left as written.
            changed = sub_outside_code(_WIKILINK_BODY, relink, text)
            if changed != text:
                try:
                    self.write(self.relative(path), changed, expected_mtime=mtime)
                except (NotesError, OSError):
                    failed.append(referrer)
                    continue
                updated += 1
        return updated, failed

    # ── links ──────────────────────────────────────────────────────────────
    def _names(self) -> dict[str, list[str]]:
        names: dict[str, list[str]] = {}
        for item in self.files():
            names.setdefault(_norm(item.name), []).append(item.path)
        return names

    def resolve(self, target: str, *, from_path: str = "") -> str | None:
        """Obsidian's rule: a path if it is one, else the shortest path with that name."""
        if not target.strip():
            return from_path or None
        cleaned = target.replace("\\", "/").strip()
        if cleaned.lower().endswith(".md"):
            cleaned = cleaned[:-3]
        if "/" in cleaned:
            for item in self.files():
                if _norm(item.path[:-3]) == _norm(cleaned):
                    return item.path
        candidates = self._names().get(_norm(cleaned.rsplit("/", 1)[-1]), [])
        if not candidates:
            for item in self.files():
                note = self.parsed(item.path)
                if any(_norm(alias) == _norm(cleaned) for alias in note.aliases):
                    return item.path
            return None
        here = str(Path(from_path).parent) if from_path else ""
        return sorted(candidates, key=lambda path: (str(Path(path).parent) != here, path.count("/"), path))[0]

    def _link_view(self, from_path: str, link: Any) -> dict[str, Any]:
        resolved = self.resolve(link.target, from_path=from_path)
        return {
            "target": link.target, "heading": link.heading, "block": link.block,
            "alias": link.alias, "embed": link.embed, "line": link.line,
            "resolved": resolved,
        }

    def backlinks(self, relative: str) -> dict[str, Any]:
        """Linked mentions, and unlinked mentions of the name or an alias."""
        target = self.resolve_path(relative, must_exist=True)
        rel = self.relative(target)
        note = self.parsed(rel)
        names = [target.stem, *note.aliases]
        mention = re.compile(
            r"(?<![\[\w])(" + "|".join(re.escape(name) for name in names if name.strip()) + r")(?![\w\]])",
            re.IGNORECASE,
        )
        linked: list[dict[str, Any]] = []
        unlinked: list[dict[str, Any]] = []
        for item in self.files():
            other = self.parsed(item.path)
            lines = (self.root / item.path).read_text(encoding="utf-8", errors="replace").splitlines()
            linked_lines = set()
            for link in other.links:
                if self.resolve(link.target, from_path=item.path) == rel and item.path != rel:
                    linked_lines.add(link.line)
            for line in sorted(linked_lines):
                linked.append({"path": item.path, "name": item.name, "line": line, "context": lines[line] if line < len(lines) else "", "match": ""})
            if item.path == rel:
                continue
            for index, raw in enumerate(lines):
                if index < other.body_start_line:
                    continue
                plain = _WIKILINK_BODY.sub("", raw)
                found = mention.search(plain)
                if found:
                    unlinked.append({"path": item.path, "name": item.name, "line": index, "context": raw, "match": found.group(1)})
        return {"path": rel, "linked": linked, "unlinked": unlinked}

    def link_mention(self, source: str, line: int, target: str) -> dict[str, Any]:
        """Turn the first unlinked mention of *target* on one line into a wikilink."""
        target_path = self.resolve_path(target, must_exist=True)
        note = self.parsed(self.relative(target_path))
        path = self.resolve_path(source, must_exist=True)
        content, mtime = self._snapshot(path)
        lines = content.split("\n")
        if not 0 <= line < len(lines):
            raise NotesError("note_line_out_of_range")
        name = target_path.stem
        for candidate in [name, *note.aliases]:
            pattern = re.compile(rf"(?<![\[\w]){re.escape(candidate)}(?![\w\]])", re.IGNORECASE)
            found = pattern.search(lines[line])
            if found:
                shown = found.group(0)
                link = f"[[{name}]]" if shown == name else f"[[{name}|{shown}]]"
                lines[line] = lines[line][: found.start()] + link + lines[line][found.end() :]
                return self.write(self.relative(path), "\n".join(lines), expected_mtime=mtime)
        raise NotesError("note_mention_not_found")

    def graph(self, relative: str | None = None, depth: int = 1) -> dict[str, Any]:
        """Notes and links; around one note to *depth* when one is named (local graph)."""
        edges: set[tuple[str, str]] = set()
        unresolved: set[str] = set()
        files = self.files()
        for item in files:
            for link in self.parsed(item.path).links:
                resolved = self.resolve(link.target, from_path=item.path)
                if resolved and resolved != item.path:
                    edges.add((item.path, resolved))
                elif not resolved and link.target:
                    unresolved.add(link.target)
        nodes = {item.path for item in files}
        if relative is not None:
            start = self.relative(self.resolve_path(relative, must_exist=True))
            keep = {start}
            queue = deque([(start, 0)])
            while queue:
                node, level = queue.popleft()
                if level >= max(1, min(depth, 3)):
                    continue
                for a, b in edges:
                    other = b if a == node else a if b == node else None
                    if other and other not in keep:
                        keep.add(other)
                        queue.append((other, level + 1))
            nodes, edges = keep, {(a, b) for a, b in edges if a in keep and b in keep}
        incoming: dict[str, int] = {}
        for _, b in edges:
            incoming[b] = incoming.get(b, 0) + 1
        return {
            "nodes": [{"path": node, "name": Path(node).stem, "links_in": incoming.get(node, 0)} for node in sorted(nodes)],
            "edges": [{"source": a, "target": b} for a, b in sorted(edges)],
            "unresolved": sorted(unresolved) if relative is None else [],
        }

    def agent_write(self, relative: str, content: str, *, mode: str, expected_sha256: str | None) -> dict[str, Any]:
        """NOTES_PLAN — the agent's governed write, reversible by construction.

        ``create`` never overwrites; ``append`` only adds text after what is
        there; ``replace`` requires the SHA-256 of the text the agent read
        (``note_read`` returns it), and the old text goes to ``.trash`` first so
        the owner can restore it. Raiker's linked-memory folder is refused:
        memory has its own approvals.
        """
        from raiker.memory.vault import MEMORY_FOLDER

        path = self.resolve_path(relative)
        rel = self.relative(path)
        # Case-folded and by resolved location: on a case-insensitive disk
        # "raiker memory/x.md" is the same folder as the memory folder.
        memory = (self.root / MEMORY_FOLDER).resolve()
        if (
            rel.split("/", 1)[0].casefold() == MEMORY_FOLDER.casefold()
            or path == memory
            or memory in path.parents
        ):
            raise NotesError("note_in_memory_folder")
        if len(content.encode("utf-8")) > MAX_NOTE_BYTES:
            raise NotesError("note_too_large")
        previous: str | None = None
        saved_content = content
        with self._lock:
            exists = path.exists()
            if mode == "create":
                if exists:
                    raise NotesError("note_exists")
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self._temporary(path, content)
                try:
                    _move_no_replace(temporary, path)
                finally:
                    temporary.unlink(missing_ok=True)
            elif mode in ("append", "replace"):
                if not exists:
                    raise NotesError("note_not_found")
                current, mtime = self._snapshot(path)
                if mode == "replace":
                    if not expected_sha256 or note_sha256(current) != expected_sha256.strip().lower():
                        raise NotesError("note_changed_elsewhere")
                    previous = current
                    updated = content
                else:
                    joiner = "" if not current or current.endswith("\n") else "\n"
                    updated = current + joiner + content
                if len(updated.encode("utf-8")) > MAX_NOTE_BYTES:
                    raise NotesError("note_too_large")
                # The lock is already held: swap the file in here rather than
                # through write(). Check the revision before the old text goes to
                # .trash, so a refused write leaves no trash copy behind.
                temporary = self._temporary(path, updated)
                trash_path: Path | None = None
                try:
                    if path.stat().st_mtime != mtime:
                        raise NotesError("note_changed_elsewhere")
                    if previous is not None:
                        trash_path = self.trash_path(rel)
                        trash_path = trash_path.with_name(
                            f"{trash_path.stem} {datetime.now():%Y%m%d%H%M%S%f}{trash_path.suffix}"
                        )
                        trash_path.parent.mkdir(parents=True, exist_ok=True)
                        self.trash_path(rel)
                        trash_path.write_text(previous, encoding="utf-8", newline="\n")
                    if temporary.stat().st_mtime == mtime:
                        os.utime(temporary, (mtime, mtime + 0.001))
                    temporary.replace(path)
                except BaseException:
                    if trash_path is not None:
                        trash_path.unlink(missing_ok=True)
                    raise
                finally:
                    temporary.unlink(missing_ok=True)
                if trash_path is not None:
                    previous = trash_path.relative_to(self.root).as_posix()
                saved_content = updated
            else:
                raise NotesError("note_write_mode_invalid")
        self._cache.pop(rel, None)
        return {"path": rel, "mode": mode, "sha256": note_sha256(_note_text(saved_content)), "previous_version": previous}

    def property_table(self) -> dict[str, Any]:
        """Each note's properties and tags, and every property key in use (sorted)."""
        rows: list[dict[str, Any]] = []
        keys: set[str] = set()
        for item in self.files():
            note = self.parsed(item.path)
            properties = {str(key): value for key, value in note.properties.items()}
            keys.update(properties)
            rows.append({"path": item.path, "name": item.name, "mtime": item.mtime,
                         "tags": list(note.tags), "properties": properties})
        return {"keys": sorted(keys, key=str.lower), "rows": rows}

    def tags(self) -> list[dict[str, Any]]:
        counts: dict[str, tuple[str, int]] = {}
        for item in self.files():
            for tag in self.parsed(item.path).tags:
                shown, count = counts.get(tag.lower(), (tag, 0))
                counts[tag.lower()] = (shown, count + 1)
        return [{"tag": shown, "count": count} for shown, count in sorted(counts.values(), key=lambda pair: (-pair[1], pair[0].lower()))]

    # ── search ─────────────────────────────────────────────────────────────
    def search(self, query: str, *, limit: int = 50) -> list[dict[str, Any]]:
        terms = _parse_query(query)
        if not terms:
            return []
        results: list[dict[str, Any]] = []
        for item in self.files():
            note = self.parsed(item.path)
            content = (self.root / item.path).read_text(encoding="utf-8", errors="replace")
            lines = content.splitlines()
            hit_line: int | None = None
            ok = True
            for negate, op, value in terms:
                matched, line = _match(op, value, item, note, content, lines)
                if negate:
                    matched, line = not matched, None
                if not matched:
                    ok = False
                    break
                if hit_line is None and line is not None:
                    hit_line = line
            if ok:
                snippet = lines[hit_line] if hit_line is not None and hit_line < len(lines) else (lines[note.body_start_line] if note.body_start_line < len(lines) else "")
                results.append({"path": item.path, "name": item.name, "line": hit_line, "snippet": snippet[:240], "mtime": item.mtime})
            if len(results) >= limit:
                break
        results.sort(key=lambda row: (row["line"] is None, -row["mtime"]))
        return results

    # ── daily notes and templates ──────────────────────────────────────────
    def daily(self, when: datetime | None = None, *, folder: str = "Daily", template: str | None = None) -> dict[str, Any]:
        moment = when or datetime.now()
        relative = f"{folder.strip('/')}/{moment:%Y-%m-%d}.md" if folder else f"{moment:%Y-%m-%d}.md"
        path = self.resolve_path(relative)
        if not path.exists():
            body = template if template is not None else "# {{date}}\n\n"
            try:
                return self.create(relative, fill_template(body, title=path.stem, when=moment))
            except NotesError as error:
                if str(error) != "note_exists":
                    raise
        return self.read(self.relative(path))


def _split_target(body: str) -> tuple[str, str]:
    """``Note#Heading|alias`` → (``Note``, ``#Heading|alias``)."""
    cut = min((body.find(mark) for mark in "#|" if mark in body), default=len(body))
    return body[:cut].strip(), body[cut:]


def fill_template(template: str, *, title: str, when: datetime) -> str:
    """Obsidian's ``{{title}}``, ``{{date}}``, ``{{time}}`` and ``{{date:FORMAT}}``."""

    def moment_format(fmt: str) -> str:
        table = {"YYYY": "%Y", "YY": "%y", "MMMM": "%B", "MMM": "%b", "MM": "%m", "DD": "%d",
                 "dddd": "%A", "ddd": "%a", "HH": "%H", "mm": "%M", "ss": "%S"}
        return re.sub("|".join(sorted(table, key=len, reverse=True)), lambda m: table[m.group(0)], fmt)

    def replace(match: re.Match[str]) -> str:
        key, _, fmt = match.group(1).partition(":")
        key = key.strip().lower()
        if key == "title":
            return title
        if key == "date":
            return when.strftime(moment_format(fmt or "YYYY-MM-DD"))
        if key == "time":
            return when.strftime(moment_format(fmt or "HH:mm"))
        return match.group(0)

    return re.sub(r"\{\{([^}]+)\}\}", replace, template)


def _parse_query(query: str) -> list[tuple[bool, str, str]]:
    tokens = re.findall(r'-?\[[^\]]+\]|-?\w[\w-]*:(?:"[^"]*"|\([^)]*\)|\S+)|-?"[^"]+"|\S+', query)
    terms: list[tuple[bool, str, str]] = []
    for token in tokens:
        negate = token.startswith("-") and len(token) > 1
        body = token[1:] if negate else token
        if body.upper() == "OR":
            continue
        if body.startswith("[") and body.endswith("]"):
            terms.append((negate, "property", body[1:-1]))
            continue
        op_match = re.match(r'^(file|path|tag|line|task|task-todo|task-done|content|section):(.*)$', body)
        if op_match:
            value = op_match.group(2).strip('"()')
            terms.append((negate, op_match.group(1), value))
        else:
            terms.append((negate, "content", body.strip('"')))
    return terms


def _match(op: str, value: str, item: NoteFile, note: ParsedNote, content: str, lines: list[str]) -> tuple[bool, int | None]:
    needle = value.lower()
    if op == "file":
        return needle in item.name.lower(), None
    if op == "path":
        return needle in item.path.lower(), None
    if op == "tag":
        wanted = needle.lstrip("#")
        return any(tag.lower() == wanted or tag.lower().startswith(wanted + "/") for tag in note.tags), None
    if op == "property":
        key, _, expected = value.partition(":")
        if key not in note.properties:
            return False, None
        if not expected:
            return True, None
        actual = note.properties[key]
        values = actual if isinstance(actual, list) else [actual]
        options = [option.strip().lower() for option in expected.split(" OR ")]
        return any(str(v).lower() in options for v in values) or (expected.lower() == "null" and actual in (None, [])), None
    if op in {"task", "task-todo", "task-done"}:
        for task in note.tasks:
            if needle in task.text.lower() and (op == "task" or task.done == (op == "task-done")):
                return True, task.line
        return False, None
    if op == "line":
        words = needle.split()
        for index, line in enumerate(lines):
            if all(word in line.lower() for word in words):
                return True, index
        return False, None
    for index, line in enumerate(lines):
        if needle in line.lower():
            return True, index
    return needle in item.name.lower(), None
