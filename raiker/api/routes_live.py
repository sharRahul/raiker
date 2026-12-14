"""A change feed for the pages that watch records move: Goals, Tasks, Routines.

Those pages used to poll their whole list every 5 or 15 seconds, so a task
could sit at "queued" on screen for up to 15 seconds after it started, and an
idle page kept re-reading lists that had not changed. This stream does the
cheap part on the server instead: once a second it reads the revision of each
topic and sends only the topics that changed. The page then re-reads that topic.

The events carry topic names and opaque version strings and nothing else, which
is why the stream can bypass the response redactor (which would buffer it): there
is no record content in it to redact. A page that cannot hold the stream open
falls back to its own polling.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from raiker.api.dependencies import authenticate
from raiker.api.dependencies import workspace_root as _ws
from raiker.storage.sqlite import SQLiteStore

router = APIRouter()

#: How often the fingerprints are read, and how often an idle stream says it is alive.
POLL_S = 1.0
KEEPALIVE_S = 15.0

_TOPICS = ("tasks", "goals", "routines")


def topic_versions(connection: Any) -> dict[str, str]:
    """Revisions are maintained by triggers in the same transaction as each change."""
    return {str(row[0]): str(row[1]) for row in connection.execute("SELECT topic, revision FROM live_topic_revisions")}


def _sse_event(name: str, data: dict[str, object]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


@router.get("/api/live/changes")
async def live_changes(request: Request, topics: str = "tasks,goals,routines") -> StreamingResponse:
    """Server-sent ``change`` events, ``{"topic": ..., "version": ...}``, as records move."""
    authenticate(request)
    wanted = [topic for topic in topics.split(",") if topic in _TOPICS] or list(_TOPICS)
    store = SQLiteStore(_ws(request))

    def read() -> dict[str, str]:
        every = topic_versions(store.connect())
        return {topic: every[topic] for topic in wanted}

    async def gen() -> AsyncIterator[str]:
        seen = await asyncio.to_thread(read)
        # The opening versions, so a page knows the baseline it is watching from.
        yield _sse_event("hello", {"versions": seen})
        quiet = 0.0
        while not await request.is_disconnected():
            await asyncio.sleep(POLL_S)
            now = await asyncio.to_thread(read)
            changed = [topic for topic in wanted if now.get(topic) != seen.get(topic)]
            for topic in changed:
                yield _sse_event("change", {"topic": topic, "version": now[topic]})
            seen = now
            quiet = 0.0 if changed else quiet + POLL_S
            if quiet >= KEEPALIVE_S:
                quiet = 0.0
                yield ": keep-alive\n\n"

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
