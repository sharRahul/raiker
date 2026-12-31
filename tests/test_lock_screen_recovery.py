"""BUG-323, DEC-24 steps 5–6 and DEC-17 step 8 — getting back into a workspace that will not open.

Four things, each held here:

* a database a newer Raiker shaped is refused, named, and left unchanged
  (``store_schema_newer``), and every backup says which builds can open it;
* a deletion is journalled outside the database, and a restore replays the ones
  made after its backup, so a forgotten memory or a deleted conversation does
  not come back;
* the lock screen can list the workspace's backups and restore one in place:
  the database that would not open is moved into quarantine, never deleted,
  and the verified copy is switched in with one rename;
* those two routes answer only while the store will not open, only to this
  machine and only to a same-origin JSON request.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.contracts.ids import new_id
from raiker.memory.store import (
    MemoryForgetGovernance,
    MemoryGovernance,
    forget_memory,
    write_memory,
)
from raiker.storage.backup import (
    BackupError,
    backups_dir,
    create_backup,
    list_backups,
    restore_backup,
    restore_in_place,
    verify_backup,
)
from raiker.storage.deletion_journal import journal_path, read_deletions
from raiker.storage.migrations import SCHEMA_GENERATION
from raiker.storage.sqlite import SQLiteStore, invalidate_workspace_connections, store_health
from raiker.storage.store_errors import STORE_SCHEMA_NEWER, StoreUnavailableError


def _has_session(store: SQLiteStore, session_id: str) -> bool:
    return store._row("SELECT 1 FROM sessions WHERE session_id = ?", (session_id,)) is not None  # noqa: SLF001


def _governance() -> MemoryGovernance:
    return MemoryGovernance(
        source_event_id=new_id("evt_"),
        source_session_id="",
        source_turn_id=None,
        source_type="user_ui",
        confidence=1.0,
        trust_score=1.0,
        retention="until_forget",
        approval_state="approved",
        created_by="principal_owner",
    )


def _forget(root: Path, store: SQLiteStore, memory_id: str) -> None:
    assert forget_memory(
        memory_id,
        workspace_root=root,
        store=store,
        governance=MemoryForgetGovernance(
            source_event_id=new_id("evt_"),
            source_session_id="",
            source_turn_id=None,
            source_type="user_ui",
            deleted_by="principal_owner",
        ),
        owner_principal_id="principal_owner",
    )


def _damage(root: Path) -> None:
    invalidate_workspace_connections(root)
    database = root / ".raiker" / "raiker.db"
    data = bytearray(database.read_bytes())
    data[16:4096] = os.urandom(4080)
    database.write_bytes(bytes(data))


def _make_newer(root: Path) -> None:
    connection = SQLiteStore(root).connect()
    connection.execute(f"PRAGMA user_version = {SCHEMA_GENERATION + 5}")
    connection.commit()
    invalidate_workspace_connections(root)


# ── DEC-17 step 8 ────────────────────────────────────────────────────────────


def test_every_bootstrap_writes_this_builds_generation(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    assert store.connect().execute("PRAGMA user_version").fetchone()[0] == SCHEMA_GENERATION


def test_a_database_a_newer_raiker_shaped_is_refused_and_unchanged(tmp_path: Path) -> None:
    SQLiteStore(tmp_path).create_session("sess_newer", str(tmp_path))
    _make_newer(tmp_path)
    before = (tmp_path / ".raiker" / "raiker.db").read_bytes()
    with pytest.raises(StoreUnavailableError) as refused:
        SQLiteStore(tmp_path)
    assert refused.value.reason == STORE_SCHEMA_NEWER
    assert str(SCHEMA_GENERATION) in refused.value.detail
    # Nothing written: no migration, no snapshot, no header change.
    assert (tmp_path / ".raiker" / "raiker.db").read_bytes() == before
    assert list_backups(tmp_path) == []
    assert store_health(tmp_path)["reason"] == STORE_SCHEMA_NEWER


def test_a_backup_records_its_generation_and_a_newer_one_is_not_restored(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    record = create_backup(store.connect(), tmp_path)
    assert record.schema_generation == SCHEMA_GENERATION and record.opens_here
    manifest = backups_dir(tmp_path) / record.backup_id / "manifest.json"
    data = json.loads(manifest.read_text())
    data["schema_generation"] = SCHEMA_GENERATION + 1
    manifest.write_text(json.dumps(data))
    checked = verify_backup(tmp_path, record.backup_id)
    assert checked.state == "newer" and not checked.opens_here
    with pytest.raises(BackupError):
        restore_backup(tmp_path, record.backup_id)


# ── DEC-24 step 5: the deletion journal ─────────────────────────────────────


def test_deletions_are_journalled_without_content(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_gone", str(tmp_path))
    memory = write_memory(
        # A secret that cannot occur by chance in a hex id or a timestamp: the
        # journal holds both, and a digit run like "1234" sometimes appears
        # in a random memory id, which made this test fail one run in ~200.
        "The vault code is quokka-river.",
        workspace_root=tmp_path,
        store=store,
        governance=_governance(),
        owner_principal_id="principal_owner",
    )
    _forget(tmp_path, store, memory.memory_id)
    assert store.delete_session("sess_gone")
    kinds = [(entry.kind, entry.object_id) for entry in read_deletions(tmp_path)]
    assert ("memory_forget", memory.memory_id) in kinds
    assert ("session_delete", "sess_gone") in kinds
    journal = journal_path(tmp_path).read_text()
    assert "quokka" not in journal and "vault code" not in journal


def test_a_restore_to_a_new_folder_does_not_bring_back_what_was_deleted_since(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_gone", str(tmp_path))
    memory = write_memory(
        "Remember the blue door.",
        workspace_root=tmp_path,
        store=store,
        governance=_governance(),
        owner_principal_id="principal_owner",
    )
    record = create_backup(store.connect(), tmp_path)
    _forget(tmp_path, store, memory.memory_id)
    assert store.delete_session("sess_gone")

    restored = restore_backup(tmp_path, record.backup_id)
    assert restored.deletions_applied["memory_forget"] == 1
    assert restored.deletions_applied["session_delete"] == 1
    copy = SQLiteStore(restored.path)
    assert not _has_session(copy, "sess_gone")
    row = copy._row(  # noqa: SLF001
        "SELECT approval_state, deleted_at FROM approved_memory WHERE memory_id = ?", (memory.memory_id,)
    )
    assert row is not None and row["approval_state"] == "forgotten" and row["deleted_at"]
    export = Path(restored.path) / ".raiker" / "memory" / f"{memory.memory_id}.md"
    assert "blue door" not in export.read_text()
    # The replay is not itself journalled into the copy.
    assert not journal_path(restored.path).exists()


def test_a_deletion_the_disk_refused_is_recorded_later_and_never_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.control.dashboard import DashboardService
    from raiker.storage import deletion_journal

    store = SQLiteStore(tmp_path)
    for session in ("gone", "later"):
        store.create_session(session, "/w")
    record = create_backup(store.connect(), tmp_path)
    append = deletion_journal._append
    full = True

    def disk(*args: object) -> None:
        if full:
            raise OSError(28, "No space left on device")
        append(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(deletion_journal, "_append", disk)
    store.delete_session("gone")
    assert read_deletions(tmp_path) == []
    assert DashboardService(tmp_path).get_diagnostics("principal_owner").deletions_not_recorded == 1
    # A copy that would bring it back is refused, and nothing is left behind.
    with pytest.raises(BackupError) as refused:
        restore_backup(tmp_path, record.backup_id)
    assert refused.value.reason == "deletions_not_recorded"

    full = False
    store.delete_session("later")
    assert [entry.object_id for entry in read_deletions(tmp_path)] == ["gone", "later"]
    assert deletion_journal.pending_deletions(store) == 0
    assert restore_backup(tmp_path, record.backup_id).deletions_applied["session_delete"] == 2


def test_a_restore_first_records_what_was_still_waiting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("gone", "/w")
    record = create_backup(store.connect(), tmp_path)
    with monkeypatch.context() as stopped:
        stopped.setattr("raiker.storage.stores.conversations.flush_deletions", lambda _store: 1)
        store.delete_session("gone")
    assert read_deletions(tmp_path) == []
    assert restore_backup(tmp_path, record.backup_id).deletions_applied["session_delete"] == 1


def _unwritable(monkeypatch: pytest.MonkeyPatch) -> None:
    def disk(*_args: object) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("raiker.storage.deletion_journal._append", disk)


def test_a_restore_in_place_carries_over_what_was_never_recorded(tmp_path: Path) -> None:
    from raiker.storage import deletion_journal

    store = SQLiteStore(tmp_path)
    for session in ("gone", "kept"):
        store.create_session(session, "/w")
    record = create_backup(store.connect(), tmp_path)
    with pytest.MonkeyPatch.context() as full:
        _unwritable(full)
        store.delete_session("gone")
        _make_newer(tmp_path)
        # Still no room for the record: the deletion holds all the same.
        result = restore_in_place(tmp_path, record.backup_id)
        reopened = SQLiteStore(tmp_path)
        assert not _has_session(reopened, "gone")
        assert _has_session(reopened, "kept")
        assert deletion_journal.pending_deletions(reopened) == 1
    assert result.deletions_checked
    assert result.deletions_applied["session_delete"] == 1
    assert read_deletions(tmp_path) == []
    assert deletion_journal.flush_deletions(reopened) == 0
    assert [entry.object_id for entry in read_deletions(tmp_path)] == ["gone"]


def test_a_restore_says_when_it_could_not_check_for_deletions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SQLiteStore(tmp_path)
    record = create_backup(store.connect(), tmp_path)
    assert restore_backup(tmp_path, record.backup_id).deletions_checked
    _damage(tmp_path)
    assert not restore_in_place(tmp_path, record.backup_id).deletions_checked


def test_an_unreadable_count_is_not_reported_as_none_waiting(tmp_path: Path) -> None:
    from raiker.control.dashboard import DashboardService
    from raiker.storage import deletion_journal

    store = SQLiteStore(tmp_path)
    record = create_backup(store.connect(), tmp_path)
    with store.connect() as connection:
        connection.execute("DROP TABLE pending_deletions")
    assert deletion_journal.pending_deletions(store) is None
    assert deletion_journal.flush_deletions(store) is None
    assert DashboardService(tmp_path).get_diagnostics("principal_owner").deletions_not_recorded is None
    assert not restore_backup(tmp_path, record.backup_id).deletions_checked


def test_fifty_thousand_deletions_are_recorded_in_order_a_batch_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from raiker.storage import deletion_journal

    store = SQLiteStore(tmp_path)
    count = 50_000
    deletion_journal.adopt_deletions(store, [
        {"kind": "session_delete", "object_id": f"s{n}", "owner_principal_id": "", "at": "2026-12-30T00:00:00Z",
         "source_session_id": None}
        for n in range(count)
    ])
    sizes: list[int] = []
    append = deletion_journal._append

    def counted(root: str | Path, lines: list[str]) -> None:
        sizes.append(len(lines))
        append(root, lines)

    monkeypatch.setattr(deletion_journal, "_append", counted)
    # An ordinary pass stops when its time is up and says what is left.
    assert deletion_journal.flush_deletions(store, within=0) == count - deletion_journal.FLUSH_BATCH
    assert deletion_journal.flush_deletions(store, within=None) == 0
    assert max(sizes) == deletion_journal.FLUSH_BATCH
    assert [entry.object_id for entry in read_deletions(tmp_path)] == [f"s{n}" for n in range(count)]


def test_a_line_the_disk_cut_short_does_not_spoil_the_next(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("gone", "/w")
    journal_path(tmp_path).parent.mkdir(parents=True, exist_ok=True)
    journal_path(tmp_path).write_text('{"kind":"session_del', encoding="utf-8")
    store.delete_session("gone")
    assert [entry.object_id for entry in read_deletions(tmp_path)] == ["gone"]


def test_a_purge_since_the_backup_is_purged_from_the_restore(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    memory = write_memory(
        "Delete me for good.",
        workspace_root=tmp_path,
        store=store,
        governance=_governance(),
        owner_principal_id="principal_owner",
    )
    record = create_backup(store.connect(), tmp_path)
    store.delete_approved_memory(memory.memory_id)
    restored = restore_backup(tmp_path, record.backup_id)
    assert restored.deletions_applied["memory_purge"] == 1
    copy = SQLiteStore(restored.path)
    assert copy._row("SELECT 1 FROM approved_memory WHERE memory_id = ?", (memory.memory_id,)) is None  # noqa: SLF001


def test_a_project_and_a_picture_deleted_since_the_backup_stay_deleted(tmp_path: Path) -> None:
    # BUG-324 — the journal had three kinds; a project deleted, or a picture
    # removed for good, after the backup came back with a restore.
    store = SQLiteStore(tmp_path)
    store.create_project("proj_gone", "Gone", "projects/gone")
    store.create_project("proj_kept", "Kept", "projects/kept")
    store.save_attachment(
        attachment_id="att_pic",
        kind="generated_image",
        filename="pic.png",
        media_type="image/png",
        sha256="pic",
        data=b"\x89PNG\r\n\x1a\n" + b"\x00" * 32,
        owner_principal_id="principal_owner",
    )
    store.record_image_generation(
        generation_id="img_gone",
        owner_principal_id="principal_owner",
        profile_id="openai-hosted",
        provider="openai",
        model="gpt-image-1",
        prompt="a lighthouse",
        size="1024x1024",
        status="ok",
        attachment_id="att_pic",
        media_type="image/png",
        byte_size=40,
        source_generation_id=None,
        kind="create",
    )
    record = create_backup(store.connect(), tmp_path)
    assert store.delete_project_with_orphanage("proj_gone", owner_principal_id="principal_owner")
    assert store.set_image_generation_deleted("img_gone", owner_principal_id="principal_owner", deleted=True)
    assert store.purge_image_generation("img_gone", owner_principal_id="principal_owner")
    kinds = {(entry.kind, entry.object_id) for entry in read_deletions(tmp_path)}
    assert {("project_delete", "proj_gone"), ("image_purge", "img_gone")} <= kinds
    assert "lighthouse" not in journal_path(tmp_path).read_text()

    restored = restore_backup(tmp_path, record.backup_id)
    assert restored.deletions_applied["project_delete"] == 1
    assert restored.deletions_applied["image_purge"] == 1
    copy = SQLiteStore(restored.path)
    assert copy.load_project("proj_gone") is None
    assert copy.load_project("proj_kept") is not None
    assert copy._row("SELECT 1 FROM image_generations WHERE generation_id = 'img_gone'") is None  # noqa: SLF001
    assert copy._row("SELECT 1 FROM attachments WHERE attachment_id = 'att_pic'") is None  # noqa: SLF001
    assert not journal_path(restored.path).exists()


def test_undoing_a_half_created_project_is_not_journalled(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_project("proj_undo", "Undo", "projects/undo")
    assert store.delete_project_with_orphanage("proj_undo", journal=False)
    assert read_deletions(tmp_path) == []


# ── BUG-323 / DEC-24 step 6: restoring in place ─────────────────────────────


def test_restore_in_place_quarantines_the_damaged_database_and_switches_the_copy_in(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    record = create_backup(store.connect(), tmp_path)
    store.create_session("sess_deleted_later", str(tmp_path))
    assert store.delete_session("sess_deleted_later")
    _damage(tmp_path)
    damaged = (tmp_path / ".raiker" / "raiker.db").read_bytes()
    assert store_health(tmp_path)["reason"] == "store_unreadable"

    result = restore_in_place(tmp_path, record.backup_id)
    assert store_health(tmp_path)["store"] == "ok"
    reopened = SQLiteStore(tmp_path)
    assert _has_session(reopened, "sess_kept")
    # The damaged file is kept, byte for byte, with a note of why.
    held = Path(result.quarantine)
    assert (held / "raiker.db").read_bytes() == damaged
    assert json.loads((held / "why.json").read_text())["restored_from"] == record.backup_id
    assert not (tmp_path / ".raiker" / "raiker.db.restoring").exists()


def test_a_backup_that_does_not_verify_leaves_the_workspace_as_it_was(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    record = create_backup(store.connect(), tmp_path)
    copy = backups_dir(tmp_path) / record.backup_id / "raiker.db"
    data = bytearray(copy.read_bytes())
    data[len(data) // 2] ^= 0xFF
    copy.write_bytes(bytes(data))
    _damage(tmp_path)
    before = (tmp_path / ".raiker" / "raiker.db").read_bytes()
    with pytest.raises(BackupError):
        restore_in_place(tmp_path, record.backup_id)
    assert (tmp_path / ".raiker" / "raiker.db").read_bytes() == before
    assert not (tmp_path / ".raiker" / "quarantine").exists()


# ── The lock screen's two routes ────────────────────────────────────────────


def _client(root: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, str]:
    from raiker.api.app import create_app

    monkeypatch.delenv("RAIKER_CONNECTOR_VAULT_KEY", raising=False)
    client = TestClient(create_app(root))
    token = client.post(
        "/api/auth/register", json={"username": "alice", "password": "right-pass-123"}
    ).json()["token"]
    made = client.post("/api/backups", headers={"Authorization": f"Bearer {token}"})
    assert made.status_code == 200, made.text
    return client, str(made.json()["backup_id"])


def test_the_routes_say_nothing_while_the_store_opens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, backup_id = _client(tmp_path, monkeypatch)
    listing = client.get("/api/recovery/backups")
    assert listing.status_code == 409
    assert listing.json()["detail"]["reason_code"] == "recovery_not_needed"
    restore = client.post("/api/recovery/restore", json={"backup_id": backup_id})
    assert restore.status_code == 409


def test_the_lock_screen_lists_and_restores_a_damaged_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, backup_id = _client(tmp_path, monkeypatch)
    _damage(tmp_path)
    assert client.get("/api/health").json()["reason"] == "store_unreadable"
    listing = client.get("/api/recovery/backups")
    assert listing.status_code == 200, listing.text
    body = listing.json()
    assert body["reason"] == "store_unreadable"
    assert body["schema_generation"] == SCHEMA_GENERATION
    row = body["backups"][0]
    assert row["backup_id"] == backup_id and row["opens_here"] is True
    assert row["key_fingerprint"] == body["key_fingerprint"]

    restored = client.post("/api/recovery/restore", json={"backup_id": backup_id})
    assert restored.status_code == 200, restored.text
    answer = restored.json()
    assert answer["quarantine"].startswith(".raiker/quarantine/")
    assert str(tmp_path) not in json.dumps(answer)
    assert client.get("/api/health").json()["store"] == "ok"
    # And the owner can sign in again.
    login = client.post("/api/auth/login", json={"username": "alice", "password": "right-pass-123"})
    assert login.status_code == 200, login.text


def test_a_newer_schema_is_offered_the_backups_this_build_can_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, backup_id = _client(tmp_path, monkeypatch)
    _make_newer(tmp_path)
    body = client.get("/api/recovery/backups").json()
    assert body["reason"] == STORE_SCHEMA_NEWER
    assert body["backups"][0]["opens_here"] is True
    assert client.post("/api/recovery/restore", json={"backup_id": backup_id}).status_code == 200
    assert client.get("/api/health").json()["store"] == "ok"


def test_a_restore_must_be_same_origin_json_from_this_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, backup_id = _client(tmp_path, monkeypatch)
    _damage(tmp_path)
    as_form = client.post(
        "/api/recovery/restore",
        content=json.dumps({"backup_id": backup_id}),
        headers={"Content-Type": "text/plain"},
    )
    # Refused before any handler runs: a body that is not JSON is not parsed.
    assert as_form.status_code in (415, 422)
    cross = client.post(
        "/api/recovery/restore",
        json={"backup_id": backup_id},
        headers={"Origin": "https://elsewhere.example"},
    )
    assert cross.status_code == 403
    assert cross.json()["detail"]["reason_code"] == "recovery_cross_origin"
    client.app.state.loopback_only = False  # type: ignore[attr-defined]
    exposed = client.get("/api/recovery/backups")
    assert exposed.status_code == 403
    assert exposed.json()["detail"]["reason_code"] == "recovery_loopback_only"
    # Still damaged: none of those changed anything.
    assert client.get("/api/health").json()["reason"] == "store_unreadable"


# ── Damage found past the key check (the fifth 2026-10-05 live round) ──────


def test_damage_past_the_first_page_is_unreadable_not_a_generic_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A first page that still reads, and a later page that does not."""
    from sqlcipher3 import dbapi2 as sqlite3  # type: ignore[import-untyped]

    from raiker.storage.stores.migration_runner import MigrationRunner

    SQLiteStore(tmp_path)
    invalidate_workspace_connections(tmp_path)

    def malformed(_self: object) -> None:
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(MigrationRunner, "_bootstrap", malformed)
    assert store_health(tmp_path)["reason"] == "store_unreadable"


def test_a_memory_error_is_the_files_when_a_scratch_store_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLCipher reports a page it cannot decrypt as out-of-memory under memory security."""
    from raiker.storage.stores.migration_runner import MigrationRunner

    SQLiteStore(tmp_path)
    invalidate_workspace_connections(tmp_path)

    def out_of_memory(_self: object) -> None:
        raise MemoryError

    monkeypatch.setattr(MigrationRunner, "_bootstrap", out_of_memory)
    assert store_health(tmp_path)["reason"] == "store_unreadable"
    # And when even a scratch store will not open, it really is the machine.
    monkeypatch.setattr("raiker.storage.sqlite._scratch_store_opens", lambda: False)
    assert store_health(tmp_path)["reason"] == "store_memory_lock_unavailable"


def test_a_restore_that_fails_before_moving_anything_keeps_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rollback removes only what this attempt installed: a failed first move leaves the database in place."""
    import shutil

    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    record = create_backup(store.connect(), tmp_path)
    invalidate_workspace_connections(tmp_path)
    database = tmp_path / ".raiker" / "raiker.db"
    before = database.read_bytes()

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError("file in use")

    monkeypatch.setattr(shutil, "move", refuse)
    with pytest.raises(OSError):
        restore_in_place(tmp_path, record.backup_id)
    assert database.read_bytes() == before
    assert not list((tmp_path / ".raiker").glob("raiker.db.*.restoring"))


def test_a_restore_killed_after_moving_the_database_aside_is_undone_at_start(tmp_path: Path) -> None:
    """The pending record makes the next start put the original back, never an empty store."""
    import json
    import shutil

    from raiker.storage.backup import RESTORE_PENDING, quarantine_dir

    store = SQLiteStore(tmp_path)
    store.create_session("sess_survives", str(tmp_path))
    invalidate_workspace_connections(tmp_path)
    runtime = tmp_path / ".raiker"
    held = quarantine_dir(tmp_path) / "20261215T000000"
    held.mkdir(parents=True)
    (runtime / RESTORE_PENDING).write_text(json.dumps({"quarantine": held.name, "staged": "x.restoring"}))
    shutil.move(str(runtime / "raiker.db"), str(held / "raiker.db"))  # the kill lands here
    assert _has_session(SQLiteStore(tmp_path), "sess_survives")
    assert not (runtime / RESTORE_PENDING).exists()


def test_a_store_opened_during_a_restore_waits_for_it_to_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    import raiker.storage.backup as backup

    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    record = create_backup(store.connect(), tmp_path)
    _damage(tmp_path)
    invalidate_workspace_connections(tmp_path)

    reached_replay = threading.Event()
    release = threading.Event()
    real = backup._reapply_after

    def slow_replay(*args: object, **kwargs: object) -> tuple[dict[str, int], bool]:
        reached_replay.set()
        assert release.wait(10)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(backup, "_reapply_after", slow_replay)
    restorer = threading.Thread(target=restore_in_place, args=(tmp_path, record.backup_id))
    restorer.start()
    assert reached_replay.wait(10)

    seen: list[object] = []

    def read() -> None:
        try:
            seen.append(_has_session(SQLiteStore(tmp_path), "sess_kept"))
        except Exception as error:  # noqa: BLE001 - reported by the assertion
            seen.append(error)

    reader = threading.Thread(target=read)
    reader.start()
    reader.join(0.5)
    # Still waiting: the restored copy is not published until the replay ends.
    assert reader.is_alive() and seen == []
    release.set()
    restorer.join(10)
    reader.join(10)
    assert seen == [True]


def test_a_restore_brings_back_no_live_sign_in(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    with store.connect() as connection:
        connection.execute("INSERT OR IGNORE INTO principals (principal_id, principal_type, display_name, created_at) VALUES ('p_owner', 'human', 'Owner', '2026-01-01T00:00:00Z')")
        connection.execute(
            "INSERT INTO api_sessions (session_id, principal_id, token_hash, created_at, expires_at, revoked)"
            " VALUES ('api_1', 'p_owner', 'h', '2026-01-01T00:00:00Z', '2999-01-01T00:00:00Z', 0)"
        )
    record = create_backup(store.connect(), tmp_path)
    _damage(tmp_path)
    restore_in_place(tmp_path, record.backup_id)
    row = SQLiteStore(tmp_path)._row("SELECT revoked FROM api_sessions WHERE session_id = 'api_1'")
    assert row is not None and row["revoked"] == 1


def test_a_failed_marker_write_leaves_the_workspace_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import raiker.storage.backup as backup

    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    record = create_backup(store.connect(), tmp_path)

    def failing(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(backup, "_write_durably", failing)
    with pytest.raises(OSError):
        restore_in_place(tmp_path, record.backup_id)
    # The barrier and the lock were released: the next open does not wait, and
    # a second restore is not refused as already running.
    assert backup._RESTORING == {}
    assert _has_session(SQLiteStore(tmp_path), "sess_kept")
    monkeypatch.undo()
    restore_in_place(tmp_path, record.backup_id)


def test_a_restore_live_in_another_process_is_not_rolled_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess
    import sys

    import raiker.storage.backup as backup

    runtime = tmp_path / ".raiker"
    runtime.mkdir()
    (runtime / backup.RESTORE_PENDING).write_text("{}", encoding="utf-8")
    holder = subprocess.Popen(  # noqa: S603 - this interpreter, fixed code
        [
            sys.executable,
            "-c",
            "import sys,time; from pathlib import Path; "
            "from raiker.storage.backup import _ProcessLock; "
            "lock=_ProcessLock(Path(sys.argv[1])); assert lock.try_acquire(); "
            "print('held', flush=True); time.sleep(30)",
            str(runtime),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None and holder.stdout.readline().strip() == "held"
        assert backup._held_elsewhere(runtime)
        assert backup.resolve_interrupted_restore(runtime) is False
        assert (runtime / backup.RESTORE_PENDING).is_file()
        unrelated = backup.internal_io_path(tmp_path / "other" / ".raiker")
        backup._begin_restore(unrelated)
        try:
            monkeypatch.setattr(backup, "RESTORE_WAIT_SECONDS", 0)
            with pytest.raises(backup.BackupError, match="being restored"):
                backup.wait_for_restore(runtime)
        finally:
            backup._end_restore(unrelated)
    finally:
        holder.kill()
        holder.wait()
    # Windows can release a dead process's byte-range lock after wait returns.
    # Use the same bounded wait as a host opening the workspace.
    monkeypatch.setattr(backup, "RESTORE_WAIT_SECONDS", 5)
    backup.wait_for_restore(runtime)
    assert not backup._held_elsewhere(runtime)
    assert backup.resolve_interrupted_restore(runtime) is True


def test_a_failed_restore_takes_back_the_files_it_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Additions to checkpoints were outside both rollbacks; a failure left them behind."""
    import raiker.storage.backup as backup

    checkpoints = tmp_path / ".raiker" / "checkpoints"
    checkpoints.mkdir(parents=True, exist_ok=True)
    (checkpoints / "a.bin").write_bytes(b"a")
    (checkpoints / "b.bin").write_bytes(b"b")
    store = SQLiteStore(tmp_path)
    store.create_session("sess_kept", str(tmp_path))
    record = create_backup(store.connect(), tmp_path)
    for name in ("a.bin", "b.bin"):
        (checkpoints / name).unlink()
    invalidate_workspace_connections(tmp_path)

    real_copy = backup.shutil.copy2
    copies: list[object] = []

    def copy_once_then_fail(source: object, target: object, *args: object) -> object:
        if str(target).endswith(".bin"):
            if copies:
                raise OSError("disk full")
            copies.append(target)
        return real_copy(source, target, *args)  # type: ignore[arg-type,call-overload]

    monkeypatch.setattr(backup.shutil, "copy2", copy_once_then_fail)
    with pytest.raises(OSError):
        restore_in_place(tmp_path, record.backup_id)
    assert not list(checkpoints.glob("*.bin"))


def test_a_restart_takes_back_what_an_interrupted_restore_added(tmp_path: Path) -> None:
    import json as json_module

    from raiker.storage.backup import ADDED_JOURNAL, RESTORE_PENDING, quarantine_dir

    SQLiteStore(tmp_path).create_session("sess_survives", str(tmp_path))
    invalidate_workspace_connections(tmp_path)
    runtime = tmp_path / ".raiker"
    held = quarantine_dir(tmp_path) / "20261215T000001"
    held.mkdir(parents=True)
    added = runtime / "checkpoints" / "restored.bin"
    added.parent.mkdir(parents=True, exist_ok=True)
    added.write_bytes(b"from the backup")
    outside = tmp_path / "owner-file.txt"
    outside.write_text("mine", encoding="utf-8")
    (held / ADDED_JOURNAL).write_text(
        json.dumps(str(added)) + "\n" + json.dumps(str(outside)) + "\n", encoding="utf-8"
    )
    (runtime / RESTORE_PENDING).write_text(json_module.dumps({"quarantine": held.name, "staged": "x.restoring"}))

    assert _has_session(SQLiteStore(tmp_path), "sess_survives")
    assert not added.exists()
    # A journal line outside the restored trees is never acted on.
    assert outside.read_text(encoding="utf-8") == "mine"


def test_backup_verification_covers_the_markdown_memory_mirror(tmp_path: Path) -> None:
    from raiker.storage.backup import backups_dir, verify_backup

    memory = tmp_path / ".raiker" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "note.md").write_text("kept", encoding="utf-8")
    store = SQLiteStore(tmp_path)
    record = create_backup(store.connect(), tmp_path)
    copied = backups_dir(tmp_path) / record.backup_id / "memory" / "note.md"

    copied.write_text("changed", encoding="utf-8")
    changed = verify_backup(tmp_path, record.backup_id)
    assert changed.state == "damaged" and "memory" in changed.detail

    copied.unlink()
    removed = verify_backup(tmp_path, record.backup_id)
    assert removed.state == "damaged" and "memory" in removed.detail


def test_an_older_backup_says_its_memory_mirror_was_not_checked(tmp_path: Path) -> None:
    from raiker.storage.backup import MANIFEST, backups_dir, verify_backup

    memory = tmp_path / ".raiker" / "memory"
    memory.mkdir(parents=True, exist_ok=True)
    (memory / "note.md").write_text("kept", encoding="utf-8")
    record = create_backup(SQLiteStore(tmp_path).connect(), tmp_path)
    manifest = backups_dir(tmp_path) / record.backup_id / MANIFEST
    data = json.loads(manifest.read_text(encoding="utf-8"))
    del data["trees"]["memory"]
    manifest.write_text(json.dumps(data), encoding="utf-8")

    checked = verify_backup(tmp_path, record.backup_id)
    assert checked.state == "verified" and "not checked" in checked.detail


def test_reading_a_set_aside_database_after_a_crash_leaves_it_as_it_was(tmp_path: Path) -> None:
    from raiker.storage.backup import _key_hex, _waiting_deletions
    from raiker.storage.deletion_journal import adopt_deletions

    store = SQLiteStore(tmp_path)
    adopt_deletions(store, [{"kind": "session_delete", "object_id": "gone", "owner_principal_id": "",
                             "at": "2026-12-30T00:00:00Z", "source_session_id": None}])
    # As a killed process leaves it: the last changes are only in the -wal file.
    crashed = tmp_path / "crashed"
    crashed.mkdir()
    for name in ("raiker.db", "raiker.db-wal"):
        (crashed / name).write_bytes((tmp_path / ".raiker" / name).read_bytes())
    before = {path.name: path.read_bytes() for path in crashed.iterdir()}
    assert before["raiker.db-wal"]
    rows = _waiting_deletions(crashed / "raiker.db", _key_hex(tmp_path))
    assert rows is not None
    assert [row["object_id"] for row in rows] == ["gone"]
    assert {name: (crashed / name).read_bytes() for name in before} == before
