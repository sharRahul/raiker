"""One turn in flight per conversation, enforced at the gateway (review 05 §3)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.gateway import turn_admission


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    turn_admission.reset()
    yield
    turn_admission.reset()


def test_a_claim_is_exclusive_and_only_its_holder_releases_it() -> None:
    assert turn_admission.claim("s", "t1")
    assert not turn_admission.claim("s", "t2")
    turn_admission.release("s", "t2")  # a stale release from another turn
    assert turn_admission.holder("s") == "t1"
    turn_admission.release("s", "t1")
    assert turn_admission.claim("s", "t2")


def test_a_second_send_into_a_busy_conversation_is_refused_and_the_first_is_freed(
    tmp_path: Path, mark_model_ready: Callable[..., None]
) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    mark_model_ready(ws)
    client = TestClient(create_app(ws))
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    session_id = client.post("/api/prompts", json={"text": "hello"}, headers=headers).json()["session_id"]
    # The first turn settled and gave the conversation back.
    assert turn_admission.holder(session_id) is None

    turn_admission.claim(session_id, "turn-running-elsewhere")
    refused = client.post("/api/prompts", json={"text": "again", "session_id": session_id}, headers=headers)
    assert refused.status_code == 200
    assert refused.json()["status"] == "failed"
    assert "already answering" in refused.json()["message"]
    assert turn_admission.holder(session_id) == "turn-running-elsewhere"
