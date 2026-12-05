"""06 §5 — project agent presets: named, versioned, and granting nothing.

Every write is a human owner action. A preset names a persona and/or a model;
it carries no tool, grant or data scope, so it can never restore something the
owner has revoked (see ``raiker/presets.py``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar, cast

from fastapi import APIRouter, Request, status

from raiker import presets
from raiker.api.dependencies import authenticate, refusal, require_human
from raiker.api.dependencies import workspace_root as _ws
from raiker.api.schemas import PresetRequest, SessionPresetRequest, serialize_dto
from raiker.api.wire.presets import PresetList, PresetView, SessionPresetSet
from raiker.storage.sqlite import SQLiteStore

router = APIRouter()
T = TypeVar("T")

_NOT_FOUND = {"unknown_project", "unknown_preset", "session_not_found", "unknown_persona"}


def _caller(request: Request, *, human: bool) -> tuple[SQLiteStore, str]:
    _session, principal = authenticate(request)
    if human:
        require_human(principal)
    store = SQLiteStore(_ws(request))
    user_id = store.principal_user_id(principal.principal_id)
    if not user_id:
        raise refusal(status.HTTP_403_FORBIDDEN, "preset_user_unknown")
    return store, user_id


def _run(action: Callable[[], T]) -> T:
    try:
        return action()
    except presets.PresetError as exc:
        code = status.HTTP_404_NOT_FOUND if exc.reason in _NOT_FOUND else (
            status.HTTP_409_CONFLICT if exc.reason == "preset_outside_project" else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise refusal(code, exc.reason) from None


def _view(preset: presets.Preset) -> PresetView:
    return cast(PresetView, preset.view())


@router.get("/api/projects/{project_id}/presets")
async def list_presets(project_id: str, request: Request) -> dict[str, Any]:
    store, user_id = _caller(request, human=False)
    answer: PresetList = {"presets": [_view(p) for p in presets.list_presets(store, user_id, project_id)]}
    return serialize_dto(answer)


@router.post("/api/projects/{project_id}/presets", status_code=status.HTTP_201_CREATED)
async def create_preset(project_id: str, body: PresetRequest, request: Request) -> dict[str, Any]:
    store, user_id = _caller(request, human=True)
    answer = _view(_run(lambda: presets.create_preset(store, user_id, project_id, body.model_dump())))
    return serialize_dto(answer)


@router.put("/api/presets/{preset_id}")
async def update_preset(preset_id: str, body: PresetRequest, request: Request) -> dict[str, Any]:
    """Save a new version. Conversations keep the version they recorded."""
    store, user_id = _caller(request, human=True)
    answer = _view(_run(lambda: presets.update_preset(store, user_id, preset_id, body.model_dump())))
    return serialize_dto(answer)


@router.put("/api/sessions/{session_id}/preset")
async def set_session_preset(session_id: str, body: SessionPresetRequest, request: Request) -> dict[str, Any]:
    """Switch the conversation's preset; its next turns use that version."""
    store, user_id = _caller(request, human=True)
    preset = _run(lambda: presets.set_session_preset(store, user_id, session_id, body.preset_id))
    answer: SessionPresetSet = {"ok": True, "session_id": session_id, "preset": _view(preset) if preset else None}
    return serialize_dto(answer)
