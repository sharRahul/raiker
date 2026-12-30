"""Named toolsets: what the Tools menu, a channel and the Permissions page offer.

Every write is an authenticated, human-only owner action, never a model tool.
Tool names are checked against the catalogue, and a set only ever narrows a
turn (see ``raiker/toolsets.py``).
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Request, status

from raiker import toolsets
from raiker.api.dependencies import authenticate, refusal, require_human
from raiker.api.dependencies import workspace_root as _ws
from raiker.api.schemas import ToolsetRequest, serialize_dto
from raiker.api.wire.toolsets import ToolsetList, ToolsetRemoved, ToolsetTool, ToolsetView
from raiker.events.types import make_event
from raiker.events.writer import EventLogWriter
from raiker.storage.sqlite import SQLiteStore

router = APIRouter()

_CONFLICTS = {"toolset_name_taken", "too_many_toolsets", "toolset_in_use", "toolset_built_in"}


def _caller(request: Request, *, human: bool) -> tuple[SQLiteStore, str]:
    _session, principal = authenticate(request)
    if human:
        require_human(principal)
    store = SQLiteStore(_ws(request))
    user_id = store.principal_user_id(principal.principal_id)
    if not user_id:
        raise refusal(status.HTTP_403_FORBIDDEN, "toolset_user_unknown")
    return store, user_id


def _saved(action: Any) -> Any:
    try:
        return action()
    except toolsets.ToolsetError as exc:
        code = status.HTTP_409_CONFLICT if exc.code in _CONFLICTS else status.HTTP_422_UNPROCESSABLE_CONTENT
        raise refusal(code, exc.code) from None


def _record(store: SQLiteStore, event_type: str, payload: dict[str, object]) -> None:
    EventLogWriter(store).append(make_event(
        session_id="toolsets", turn_id=None, event_type=event_type, actor="owner", payload=payload,
    ))


def _view(store: SQLiteStore, user_id: str, toolset_id: str) -> ToolsetView:
    found = next(one for one in toolsets.list_toolsets(store, user_id) if one.toolset_id == toolset_id)
    return cast(ToolsetView, found.public())


@router.get("/api/toolsets")
async def list_toolsets(request: Request, session_id: str | None = None) -> dict[str, Any]:
    """The toolsets a turn may use, the tools a set may name, and one conversation's choice."""
    store, user_id = _caller(request, human=False)
    selected: str | None = None
    if session_id:
        session = store.load_session(session_id)
        if session is not None and session.get("user_id") not in (None, user_id):
            raise refusal(status.HTTP_404_NOT_FOUND, "session_not_found")
        selected = str((session or {}).get("toolset_id") or "") or None
    answer: ToolsetList = {
        "toolsets": [cast(ToolsetView, one.public()) for one in toolsets.list_toolsets(store, user_id)],
        "tools": [cast(ToolsetTool, row) for row in toolsets.tool_catalogue()],
        "selected_id": selected,
    }
    return serialize_dto(answer)


@router.post("/api/toolsets", status_code=status.HTTP_201_CREATED)
async def create_toolset(body: ToolsetRequest, request: Request) -> dict[str, Any]:
    """Add a toolset. Its name must be free on this account."""
    store, user_id = _caller(request, human=True)
    created = _saved(lambda: toolsets.create_toolset(store, user_id, body.model_dump()))
    _record(store, "toolset_saved", {"toolset_id": created.toolset_id, "tools": list(created.tools)})
    answer: ToolsetView = _view(store, user_id, created.toolset_id)
    return serialize_dto(answer)


@router.put("/api/toolsets/{toolset_id}")
async def update_toolset(toolset_id: str, body: ToolsetRequest, request: Request) -> dict[str, Any]:
    """Replace a toolset. A turn already running keeps the list it started with."""
    store, user_id = _caller(request, human=True)
    updated = _saved(lambda: toolsets.update_toolset(store, user_id, toolset_id, body.model_dump()))
    if updated is None:
        raise refusal(status.HTTP_404_NOT_FOUND, "unknown_toolset")
    _record(store, "toolset_saved", {"toolset_id": toolset_id, "tools": list(updated.tools)})
    answer: ToolsetView = _view(store, user_id, toolset_id)
    return serialize_dto(answer)


@router.delete("/api/toolsets/{toolset_id}")
async def delete_toolset(toolset_id: str, request: Request) -> dict[str, Any]:
    """Remove a toolset no channel uses. Conversations that used it do not fall back to all tools."""
    store, user_id = _caller(request, human=True)
    conversations = next(
        (one.conversations for one in toolsets.list_toolsets(store, user_id) if one.toolset_id == toolset_id), 0
    )
    if not _saved(lambda: toolsets.delete_toolset(store, user_id, toolset_id)):
        raise refusal(status.HTTP_404_NOT_FOUND, "unknown_toolset")
    _record(store, "toolset_deleted", {"toolset_id": toolset_id, "conversations": conversations})
    answer: ToolsetRemoved = {"ok": True, "toolset_id": toolset_id, "conversations": conversations}
    return serialize_dto(answer)
