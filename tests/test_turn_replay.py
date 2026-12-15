"""A reloaded page rejoins the turn it was watching (GET /api/sessions/{id}/live-turn)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raiker.api.app import create_app
from raiker.cli.principal_resolver import bootstrap_owner
from raiker.contracts.models import AgentResponse
from raiker.contracts.streaming import FINAL, TEXT_DELTA, StreamEvent
from raiker.gateway import turn_replay


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    turn_replay.reset()
    yield
    turn_replay.reset()


def _final(session_id: str, turn_id: str) -> StreamEvent:
    return StreamEvent(
        kind=FINAL,
        response=AgentResponse(
            request_id="req", session_id=session_id, turn_id=turn_id, status="completed", message="done"
        ),
    )


def test_a_late_reader_replays_what_it_missed_then_follows_live() -> None:
    async def scenario() -> list[str]:
        turn = turn_replay.begin("s1", "t1")
        turn.add(StreamEvent(kind=TEXT_DELTA, text="Hel"))
        seen: list[str] = []

        async def read() -> None:
            async for _index, event in turn.follow(0):
                seen.append(event.kind if event.kind == FINAL else str(event.text))

        reader = asyncio.create_task(read())
        await asyncio.sleep(0)
        turn.add(StreamEvent(kind=TEXT_DELTA, text="lo"))
        turn.add(_final("s1", "t1"))
        turn.close()
        await asyncio.wait_for(reader, 1)
        return seen

    assert asyncio.run(scenario()) == ["Hel", "lo", FINAL]


def test_following_from_an_offset_skips_what_the_page_already_has() -> None:
    async def scenario() -> list[str]:
        turn = turn_replay.begin("s1", "t1")
        for text in ("a", "b", "c"):
            turn.add(StreamEvent(kind=TEXT_DELTA, text=text))
        turn.close()
        return [str(event.text) async for _i, event in turn.follow(2)]

    assert asyncio.run(scenario()) == ["c"]


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    ws.mkdir()
    bootstrap_owner("owner", "Owner", workspace_root=ws)
    return ws


def _headers(client: TestClient) -> dict[str, str]:
    token = client.post("/api/auth/session", json={"as_principal": None}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_nothing_running_is_a_404(workspace: Path) -> None:
    client = TestClient(create_app(workspace))
    resp = client.get("/api/sessions/nope/live-turn", headers=_headers(client))
    assert resp.status_code == 404


def test_the_owner_rejoins_a_running_turn(
    workspace: Path, mark_model_ready: Callable[..., None]
) -> None:
    mark_model_ready(workspace)
    client = TestClient(create_app(workspace))
    headers = _headers(client)
    session_id = client.post("/api/prompts", json={"text": "hello"}, headers=headers).json()["session_id"]

    turn = turn_replay.begin(session_id, "turn-live", workspace=workspace)
    turn.add(StreamEvent(kind=TEXT_DELTA, text="still "))
    turn.add(StreamEvent(kind=TEXT_DELTA, text="writing"))
    turn.add(_final(session_id, "turn-live"))

    resp = client.get(f"/api/sessions/{session_id}/live-turn?after=1", headers=headers)
    assert resp.status_code == 200
    chunks = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert [chunk["kind"] for chunk in chunks] == [TEXT_DELTA, FINAL]
    assert chunks[0]["text"] == "writing"
    assert {chunk["turn_id"] for chunk in chunks} == {"turn-live"}

    # A turn that settled moments ago is still served, ending with its answer,
    # so a page that read history just before finalisation still gets it.
    turn.close()
    settled = client.get(f"/api/sessions/{session_id}/live-turn", headers=headers)
    assert settled.status_code == 200
    kinds = [json.loads(line[6:])["kind"] for line in settled.text.splitlines() if line.startswith("data: ")]
    assert kinds[-1] == FINAL and kinds.count(FINAL) == 1


def test_a_rejoin_for_one_turn_is_not_served_another(
    workspace: Path, mark_model_ready: Callable[..., None]
) -> None:
    """The first turn ended and another window started a new one: a page
    rejoining the first must not get the second's events under its prompt."""
    mark_model_ready(workspace)
    client = TestClient(create_app(workspace))
    headers = _headers(client)
    session_id = client.post("/api/prompts", json={"text": "hello"}, headers=headers).json()["session_id"]

    newer = turn_replay.begin(session_id, "turn-newer", workspace=workspace)
    newer.add(StreamEvent(kind=TEXT_DELTA, text="someone else's answer"))

    moved = client.get(f"/api/sessions/{session_id}/live-turn?after=3&turn=turn-original", headers=headers)
    assert moved.status_code == 404
    for cursor in (-1, 2):
        invalid = client.get(f"/api/sessions/{session_id}/live-turn?after={cursor}&turn=turn-newer", headers=headers)
        assert invalid.status_code == 409
        assert invalid.json()["detail"]["reason_code"] == "live_turn_cursor_invalid"
    newer.add(_final(session_id, "turn-newer"))
    served = client.get(f"/api/sessions/{session_id}/live-turn?turn=turn-newer", headers=headers)
    assert served.status_code == 200


def test_a_full_buffer_still_ends_with_the_final_event(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(turn_replay, "MAX_EVENTS", 2)

    async def scenario() -> tuple[list[str], int]:
        turn = turn_replay.begin("s1", "t1")
        for text in ("a", "b", "c", "d"):
            turn.add(StreamEvent(kind=TEXT_DELTA, text=text))
        turn.add(_final("s1", "t1"))
        turn.close()
        seen = [
            event.kind if event.kind == FINAL else event.event_type or str(event.text)
            async for _i, event in turn.follow(0)
        ]
        return seen, turn.dropped

    seen, dropped = asyncio.run(scenario())
    # The reader is told where activity is missing, and how much, before the answer.
    assert seen == ["a", "b", turn_replay.REPLAY_GAP, FINAL]
    assert dropped == 2


def test_a_live_reader_hears_of_the_gap_once_and_the_final_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(turn_replay, "MAX_EVENTS", 1)

    async def scenario() -> list[dict[str, object]]:
        turn = turn_replay.begin("s2", "t2")
        turn.add(StreamEvent(kind=TEXT_DELTA, text="a"))
        turn.add(StreamEvent(kind=TEXT_DELTA, text="b"))
        gaps: list[dict[str, object]] = []

        async def read() -> None:
            async for _i, event in turn.follow(0):
                if event.event_type == turn_replay.REPLAY_GAP:
                    gaps.append(dict(event.payload))

        reader = asyncio.create_task(read())
        await asyncio.sleep(0)
        for text in ("c", "d", "e"):
            turn.add(StreamEvent(kind=TEXT_DELTA, text=text))
            await asyncio.sleep(0)
        turn.add(_final("s2", "t2"))
        turn.close()
        await reader
        return gaps

    gaps = asyncio.run(scenario())
    assert gaps == [
        {"dropped_events": 1, "max_events": 1, "final": False},
        {"dropped_events": 4, "max_events": 1, "final": True},
    ]


def test_an_untruncated_replay_carries_no_gap_marker() -> None:
    async def scenario() -> list[str]:
        turn = turn_replay.begin("s3", "t3")
        turn.add(StreamEvent(kind=TEXT_DELTA, text="a"))
        turn.add(_final("s3", "t3"))
        turn.close()
        return [event.kind async for _i, event in turn.follow(0)]

    assert asyncio.run(scenario()) == [TEXT_DELTA, FINAL]


def test_a_failing_settlement_still_closes_the_stream_and_the_replay(
    workspace: Path,
) -> None:
    from raiker.gateway.agent_gateway import AgentGateway

    async def source():  # type: ignore[no-untyped-def]
        yield StreamEvent(kind=TEXT_DELTA, text="hi")

    async def finish(final: AgentResponse | None) -> AgentResponse:
        return AgentResponse(request_id="r", session_id="s1", turn_id="t1", status="completed", message="hi")

    def settle(final: AgentResponse | None) -> None:
        raise RuntimeError("task bookkeeping failed")

    async def scenario() -> tuple[list[str], bool]:
        live = turn_replay.begin("s1", "t1")
        seen: list[str] = []
        with pytest.raises(RuntimeError):
            async for event in AgentGateway._astream_detached(None, source(), finish, settle, live):  # type: ignore[arg-type]
                seen.append(event.kind)
        followed = [event.kind async for _i, event in live.follow(0)]
        return seen + followed, live.done

    seen, done = asyncio.run(asyncio.wait_for(scenario(), 5))
    assert seen == [TEXT_DELTA, FINAL, TEXT_DELTA, FINAL]
    assert done


def test_a_session_id_in_another_workspace_is_a_separate_stream(tmp_path: Path) -> None:
    """A workspace and its restored copy can share session ids; their streams stay apart."""
    turn_replay.reset()
    first = turn_replay.begin("s-shared", "t1", workspace=tmp_path / "a")
    second = turn_replay.begin("s-shared", "t2", workspace=tmp_path / "b")
    assert turn_replay.current("s-shared", workspace=tmp_path / "a") is first
    assert turn_replay.current("s-shared", workspace=tmp_path / "b") is second
    turn_replay.reset()
