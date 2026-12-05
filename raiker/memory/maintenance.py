"""Review 07 §4 — memory maintenance the owner reviews before anything changes.

:func:`maintenance_preview` reads; it writes nothing. It lists near-copies of
the same fact (the newest is proposed to stay) and expired memories, each with
its source and the revision it was read at.

:func:`apply_maintenance` applies only the changes the owner picked, one at a
time, and only to the revision the preview showed: a memory edited, corrected
or forgotten since then is skipped and named, never overwritten. A merge
supersedes the older copy (its history stays readable) and an expired memory is
archived (the owner can restore it). Either way the memory leaves search and
its vectors become ineligible, so an old semantic index cannot bring it back.
Each applied change is recorded in the memory's lifecycle history.
"""
from __future__ import annotations

from typing import Any

from raiker.contracts.ids import utc_now
from raiker.memory.reflect import consolidatable_rows, near_copy_groups
from raiker.storage.sqlite import SQLiteStore

MAX_ROWS = 2_000


def _revision(row: dict[str, Any]) -> str:
    return str(row.get("updated_at") or row.get("created_at") or "")


def _item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "memory_id": str(row["memory_id"]),
        "text": str(row.get("text") or ""),
        "scope": str(row.get("scope") or ""),
        "source": str(row.get("source") or ""),
        "revision": _revision(row),
        "expires_at": row.get("expires_at"),
    }


def _all_rows(store: SQLiteStore, owner: str) -> dict[str, dict[str, Any]]:
    """Every live record, archived and expired included (not forgotten or superseded)."""
    rows = store.list_approved_memory(
        limit=MAX_ROWS, include_search_disabled=True, owner_principal_id=owner, include_inactive=True
    )
    return {str(row["memory_id"]): dict(row) for row in rows}


def maintenance_preview(store: SQLiteStore, *, owner_principal_id: str) -> dict[str, Any]:
    rows = _all_rows(store, owner_principal_id)
    now = utc_now()
    duplicates = [
        {"keep": _item(rows[keeper]), "merge": [_item(rows[older]) for older in olders if older in rows]}
        for keeper, olders in near_copy_groups(
            consolidatable_rows(store, owner_principal_id=owner_principal_id, limit=MAX_ROWS)
        ).items()
        if keeper in rows
    ]
    expired = [
        _item(row)
        for row in rows.values()
        if row.get("expires_at") and str(row["expires_at"]) <= now and not row.get("archived_at")
    ]
    expired.sort(key=lambda item: str(item["expires_at"]))
    return {"duplicates": [group for group in duplicates if group["merge"]], "expired": expired}


def apply_maintenance(
    store: SQLiteStore, *, owner_principal_id: str, changes: list[dict[str, Any]]
) -> dict[str, Any]:
    """Apply the owner's picked changes; skip and name any that went stale."""
    from raiker.memory.store import set_memory_archived

    applied: list[str] = []
    skipped: list[dict[str, str]] = []
    for change in changes:
        memory_id = str(change.get("memory_id") or "")
        action = str(change.get("action") or "")
        rows = _all_rows(store, owner_principal_id)
        row = rows.get(memory_id)
        if row is None:
            skipped.append({"memory_id": memory_id, "reason": "memory_gone"})
            continue
        if _revision(row) != str(change.get("revision") or ""):
            skipped.append({"memory_id": memory_id, "reason": "memory_changed_since_preview"})
            continue
        if action == "merge":
            keep_id = str(change.get("keep_id") or "")
            keeper = rows.get(keep_id)
            if keeper is None or keep_id == memory_id or keeper.get("archived_at"):
                skipped.append({"memory_id": memory_id, "reason": "kept_memory_gone"})
                continue
            if not store.supersede_approved_memory(
                memory_id, keep_id, at=utc_now(), owner_principal_id=owner_principal_id
            ):
                skipped.append({"memory_id": memory_id, "reason": "memory_changed_since_preview"})
                continue
            store.record_memory_lifecycle_event(
                memory_id, "correct", owner_principal_id,
                {"reason": "merged_near_copy", "kept_memory_id": keep_id, "reviewed": True},
            )
        elif action == "archive":
            expires = row.get("expires_at")
            if not expires or str(expires) > utc_now():
                skipped.append({"memory_id": memory_id, "reason": "memory_not_expired"})
                continue
            if set_memory_archived(
                memory_id, archived=True, workspace_root=store.paths.workspace_root, store=store,
                owner_principal_id=owner_principal_id,
            ) is None:
                skipped.append({"memory_id": memory_id, "reason": "memory_gone"})
                continue
            store.record_memory_lifecycle_event(
                memory_id, "archive", owner_principal_id, {"reason": "expired", "reviewed": True}
            )
        else:
            skipped.append({"memory_id": memory_id, "reason": "unknown_maintenance_action"})
            continue
        applied.append(memory_id)
    return {"applied": applied, "skipped": skipped}
