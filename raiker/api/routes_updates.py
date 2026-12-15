"""What Raiker says about its own build, and about updating it.

BUG-44. The distribution design's release bar is that an owner can *understand
whether it is running* and *safely control or remove it*. Half of understanding
is knowing what "it" is: a signed release from a known channel, an unsigned test
build, or a source checkout. That answer has to come from the build that produced
the installation rather than from anything typed afterwards, and it has to be
able to say "no evidence" — which is precisely what a source checkout gets.

Two routes, and a deliberate asymmetry between them. ``GET /api/host/update``
never touches the network: it reads the installation record, the pinned channel,
and the retained recovery points, so opening the panel cannot cause an outbound
request. ``POST /api/host/update/check`` is the one that asks, and only when the
owner has pinned a channel — Raiker contacts no update service by default.

Applying an update is deliberately **not** a route. Replacing the tree that the
process is executing from, from a request that process is serving, is the wrong
place for that decision; ``raiker-app update --apply`` does it from outside the
running host, and the panel says so.
"""

from __future__ import annotations

import asyncio
import os
import threading
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, Depends, Request

from raiker.api.dependencies import authenticate as _auth
from raiker.api.dependencies import workspace_root as _ws
from raiker.api.schemas import StrictRequest, serialize_dto
from raiker.api.sessions import ApiSession
from raiker.api.wire.host import (
    UpdateApplyResult,
    UpdateCheckResult,
    UpdateDeferred,
    UpdateStatusView,
    release_target,
)
from raiker.app.installation import (
    detect_installation,
    read_last_check,
    record_check,
    update_status,
    workspace_schema_generation,
)
from raiker.app.release import TARGETS
from raiker.app.update_handoff import start_update_handoff
from raiker.app.updater import check_for_update
from raiker.runtime.authority.models import Principal

router = APIRouter()


class ApplyUpdateRequest(StrictRequest):
    confirm: bool = False


def _view(payload: dict[str, Any], workspace: str | Path) -> dict[str, Any]:
    """DEC-21 Updates — each recovery point says whether it could open this data.

    A build refuses a database a newer build shaped (``store_schema_newer``), so
    rolling back past a migration leaves the workspace locked until a backup
    from before that update is restored. Said per point: ``True`` it opens this
    data, ``False`` it would refuse it, ``None`` it is not known.
    """
    payload["targets"] = [release_target(target) for target in TARGETS]
    payload["last_check"] = read_last_check(workspace)
    generation = workspace_schema_generation(workspace)
    payload["workspace_schema_generation"] = generation
    for point in payload.get("recovery_points", []):
        recorded = point.get("schema_generation")
        point["opens_this_workspace"] = (
            None if recorded is None or generation is None else recorded >= generation
        )
    return payload


@router.get("/api/host/update")
async def get_update_status(
    request: Request,
    _auth_data: tuple[ApiSession, Principal] = Depends(_auth),
) -> dict[str, Any]:
    """Provenance, channel, and recovery points. Local reads only."""
    workspace = _ws(request)
    status = update_status(workspace, installation=detect_installation())
    answer = cast(UpdateStatusView, _view(status.to_dict(), workspace))
    return serialize_dto(answer)


@router.post("/api/host/update/check")
async def check_update(
    request: Request,
    _auth_data: tuple[ApiSession, Principal] = Depends(_auth),
) -> dict[str, Any]:
    """Ask the pinned channel once, and record what it said.

    A source checkout, an unsigned build, or an unpinned channel is answered
    without a request — the refusal is local and is the same one the status read
    already gives, so pressing the button on a development host is not a way to
    make Raiker talk to the internet.
    """
    workspace = _ws(request)
    # A network request: off the event loop, so a slow channel does not hold
    # up health, chat and every other route while it answers.
    status = await asyncio.to_thread(check_for_update, workspace)
    if status.checked_at is not None:
        record_check(workspace, status)
    checked = cast(
        UpdateCheckResult,
        _view({"ok": status.state != "unreachable", **status.to_dict()}, workspace),
    )
    return serialize_dto(checked)


def _manual_install_reason() -> str | None:
    """Why this installation cannot be replaced in place, or ``None`` if it can."""
    from raiker.app.installation import detect_installation

    if detect_installation().distribution != "desktop":
        return None
    from raiker.app.desktop_update import install_kind

    kind = install_kind()
    if kind is None:
        return "desktop_install_unknown"
    return None if kind.replaces_in_place else "desktop_update_manual"


#: Workspaces with an Apply in progress: one handoff at a time, so two
#: clicks cannot each start a helper and schedule a stop.
_APPLYING: set[str] = set()
_APPLYING_LOCK = threading.Lock()


def _waiting_keys(running: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (str(item.get("kind")), str(item.get("label"))) for item in running.get("waiting") or []
    }


@router.post("/api/host/update/apply")
async def apply_update(
    body: ApplyUpdateRequest,
    request: Request,
    _auth_data: tuple[ApiSession, Principal] = Depends(_auth),
) -> dict[str, Any]:
    """Hand a verified update to a detached helper, then stop this host.

    The helper waits for this process to exit before it re-checks the signed
    channel and changes the installation.  This response is deliberately sent
    before scheduling the stop so the browser can state why its connection is
    about to close.
    """
    from raiker.api.routes_host import _schedule_stop
    from raiker.app.host import HostControl

    workspace = _ws(request)
    key = str(workspace)
    with _APPLYING_LOCK:
        if key in _APPLYING:
            busy = cast(
                UpdateDeferred,
                {
                    "ok": False,
                    "updating": False,
                    "reason_code": "update_already_starting",
                    "message": "An update is already starting. Wait for it to finish.",
                    **HostControl(workspace).status(running=True).to_dict(),
                },
            )
            return serialize_dto(busy)
        _APPLYING.add(key)
    try:
        running = HostControl(workspace).status(running=True).to_dict()
        if running["waiting"] and not body.confirm:
            deferred = cast(
                UpdateDeferred,
                {
                    "ok": False,
                    "updating": False,
                    "reason_code": "waiting_work",
                    "message": "Update would interrupt work in progress. Confirm to continue.",
                    **running,
                },
            )
            return serialize_dto(deferred)
        checked = await asyncio.to_thread(check_for_update, workspace)
        if checked.checked_at is not None:
            record_check(workspace, checked)
        # Work can start while the channel answers. Anything new since the owner
        # decided is asked about again, confirmed or not.
        now = HostControl(workspace).status(running=True).to_dict()
        if _waiting_keys(now) - _waiting_keys(running):
            deferred_again = cast(
                UpdateDeferred,
                {
                    "ok": False,
                    "updating": False,
                    "reason_code": "waiting_work",
                    "message": "New work started while checking for the update. Confirm to continue.",
                    **now,
                },
            )
            return serialize_dto(deferred_again)
        if checked.state != "available" or checked.available is None:
            not_available = cast(
                UpdateApplyResult,
                _view(
                    {
                        "ok": False,
                        "updating": False,
                        "reason_code": f"update_{checked.state}",
                        **checked.to_dict(),
                    },
                    workspace,
                ),
            )
            return serialize_dto(not_available)
        manual = _manual_install_reason()
        if manual is not None:
            # Decided before anything stops: an MSI, DEB or RPM install is updated
            # by its own installer, so the host keeps running and says so.
            refused = cast(
                UpdateApplyResult,
                _view(
                    {
                        "ok": False,
                        "updating": False,
                        "reason_code": manual,
                        "message": (
                            f"This installation is updated by its own package. Download Raiker "
                            f"{checked.available.version} for this computer and install it; Raiker keeps running until then."
                        ),
                        **checked.to_dict(),
                    },
                    workspace,
                ),
            )
            return serialize_dto(refused)
        try:
            start_update_handoff(workspace, parent_pid=os.getpid())
        except OSError:
            no_helper = cast(
                UpdateApplyResult,
                _view(
                    {
                        "ok": False,
                        "updating": False,
                        "reason_code": "update_handoff_unavailable",
                        "message": "Raiker could not start the verified update helper.",
                        **checked.to_dict(),
                    },
                    workspace,
                ),
            )
            return serialize_dto(no_helper)
        _schedule_stop(request, 0)
        updating = cast(
            UpdateApplyResult,
            _view(
                {
                    "ok": True,
                    "updating": True,
                    "version": checked.available.version,
                    **checked.to_dict(),
                },
                workspace,
            ),
        )
        return serialize_dto(updating)
    finally:
        with _APPLYING_LOCK:
            _APPLYING.discard(key)
