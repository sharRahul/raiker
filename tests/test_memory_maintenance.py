"""Review 07 §4 — memory maintenance: a preview first, then only reviewed changes."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.ids import new_id, utc_now
from raiker.contracts.models import VectorRecord
from raiker.control.dashboard import DashboardService
from raiker.memory.retrieval import retrieve_hybrid_memory
from raiker.memory.store import MemoryGovernance, update_memory, write_memory
from raiker.vector.backends import EmbeddingBackend

OWNER = "principal_owner"
SPACE = EmbeddingBackend("bench", "local_model", "bench:space", 4)


@pytest.fixture
def service(tmp_path: Path) -> DashboardService:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=workspace)
    return DashboardService(workspace)


def _remember(service: DashboardService, text: str, created_at: str | None = None) -> str:
    memory_id = write_memory(
        text, workspace_root=service.workspace_root, scope="user", store=service.store,
        governance=MemoryGovernance("evt", "sess", None, "owner", 1, 1, "until_forget", "approved", "test"),
        owner_principal_id=OWNER,
    ).memory_id
    if created_at:
        with service.store.connect() as connection:
            connection.execute("UPDATE approved_memory SET created_at = ? WHERE memory_id = ?", (created_at, memory_id))
    return memory_id


def _expire(service: DashboardService, memory_id: str) -> None:
    with service.store.connect() as connection:
        connection.execute(
            "UPDATE approved_memory SET expires_at = ? WHERE memory_id = ?", ("2020-01-01T00:00:00Z", memory_id)
        )


def _vector(service: DashboardService, memory_id: str) -> None:
    vector_id = new_id("vec_")
    service.store.insert_vector_record(VectorRecord(
        vector_id=vector_id, content_hash="h" + vector_id, content_preview="", embedding_model=SPACE.model_label,
        dimensions=4, scope="user", sensitivity="public", created_at=utc_now(),
        embedding=json.dumps([1.0, 0.0, 0.0, 0.0]), owner_principal_id=OWNER,
    ))
    service.store.link_memory_projection(memory_id, "vector", vector_id, "v1")


def _recalled(service: DashboardService) -> set[str]:
    results = retrieve_hybrid_memory(
        store=service.store, query="zzz unrelated words", owner_principal_id=OWNER,
        embedding_backend=SPACE, query_embedder=lambda backend, query: [1.0, 0.0, 0.0, 0.0],
    )
    return {result.memory_id for result in results}


def test_the_preview_lists_copies_and_expired_items_and_changes_nothing(service: DashboardService) -> None:
    older = _remember(service, "The owner drinks oolong tea every morning.", "2026-01-01T00:00:00Z")
    newer = _remember(service, "The owner drinks oolong tea every morning!", "2026-02-01T00:00:00Z")
    stale = _remember(service, "The office wifi password rotates in March.")
    _expire(service, stale)
    preview = service.memory_maintenance_preview(OWNER)
    assert preview.ok
    [group] = preview.data["duplicates"]
    assert group["keep"]["memory_id"] == newer
    assert [item["memory_id"] for item in group["merge"]] == [older]
    assert group["merge"][0]["source"] and group["merge"][0]["revision"]
    assert [item["memory_id"] for item in preview.data["expired"]] == [stale]
    # Reading changed nothing.
    assert service.memory_maintenance_preview(OWNER).data == preview.data
    assert not service.memory_maintenance_preview("principal_nobody").ok


def test_only_picked_changes_apply_and_a_merged_copy_cannot_return(service: DashboardService) -> None:
    older = _remember(service, "Standup is at ten every weekday.", "2026-01-01T00:00:00Z")
    newer = _remember(service, "Standup is at ten every weekday!", "2026-02-01T00:00:00Z")
    stale = _remember(service, "Parking pass expires soon.")
    _expire(service, stale)
    for memory_id in (older, newer, stale):
        _vector(service, memory_id)
    preview = service.memory_maintenance_preview(OWNER).data
    merge = preview["duplicates"][0]["merge"][0]
    result = service.apply_memory_maintenance(
        [{"action": "merge", "memory_id": older, "keep_id": newer, "revision": merge["revision"]}], OWNER
    )
    assert result.data == {"applied": [older], "skipped": []}
    recalled = _recalled(service)
    assert older not in recalled and newer in recalled
    # The expired item was not picked, so it is untouched (and, expired, not recalled).
    assert [item["memory_id"] for item in service.memory_maintenance_preview(OWNER).data["expired"]] == [stale]
    assert stale not in recalled
    history = service.memory_history(older, OWNER)
    assert any(event["action"] == "correct" for event in history.data["events"])


def test_a_stale_preview_cannot_change_a_newer_revision(service: DashboardService) -> None:
    older = _remember(service, "Deploys happen on Fridays at noon.", "2026-01-01T00:00:00Z")
    newer = _remember(service, "Deploys happen on Fridays at noon!", "2026-02-01T00:00:00Z")
    stale = _remember(service, "The trial licence ends in May.")
    _expire(service, stale)
    preview = service.memory_maintenance_preview(OWNER).data
    revision = preview["duplicates"][0]["merge"][0]["revision"]
    expired_revision = preview["expired"][0]["revision"]
    assert update_memory(
        older, text="Deploys happen on Thursdays at noon.", workspace_root=service.workspace_root,
        store=service.store, owner_principal_id=OWNER,
    ) is not None
    result = service.apply_memory_maintenance(
        [
            {"action": "merge", "memory_id": older, "keep_id": newer, "revision": revision},
            {"action": "archive", "memory_id": stale, "revision": expired_revision},
        ],
        OWNER,
    )
    assert result.data["applied"] == [stale]
    assert result.data["skipped"] == [{"memory_id": older, "reason": "memory_changed_since_preview"}]
    assert service.memory_maintenance_preview(OWNER).data["expired"] == []


def test_archive_refuses_a_memory_that_has_not_expired(service: DashboardService) -> None:
    live = _remember(service, "The owner prefers dark mode.")
    revision = next(
        row for row in service.store.list_approved_memory(owner_principal_id=OWNER) if row["memory_id"] == live
    )
    rev = str(revision.get("updated_at") or revision.get("created_at"))
    result = service.apply_memory_maintenance([{"action": "archive", "memory_id": live, "revision": rev}], OWNER)
    assert result.data["skipped"] == [{"memory_id": live, "reason": "memory_not_expired"}]
