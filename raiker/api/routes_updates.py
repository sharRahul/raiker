"""What Raiker says about its own build, and about updating it.

BUG-44. The distribution design's release bar is that an owner can *understand
whether it is running* and *safely control or remove it*. Half of understanding
is knowing what "it" is: a signed release from a known channel, an unsigned test
build, or a source checkout. That answer has to come from the build that produced
the installation rather than from anything typed afterwards, and it has to be
able to say "no evidence" — which is precisely what a source checkout gets.

``GET /api/host/update`` never touches the network: it reads the installation
record, the pinned channel, and the retained recovery points, so opening the
panel cannot cause an outbound request. ``POST /api/host/update/check`` asks when
the owner presses the button. ``POST /api/host/update/notice`` asks by itself, at
most once a day, and only while the owner leaves that on.

Applying an update is deliberately **not** a route. Replacing the tree that the
process is executing from, from a request that process is serving, is the wrong
place for that decision; ``raiker-app update --apply`` does it from outside the
running host, and the panel says so.
"""

from __future__ import annotations

import asyncio
import os
import threading
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from raiker.api.dependencies import authenticate as _auth
from raiker.api.dependencies import workspace_root as _ws
from raiker.api.schemas import StrictRequest, serialize_dto
from raiker.api.sessions import ApiSession
from raiker.api.wire.host import (
    NewVersionView,
    UpdateApplyResult,
    UpdateCheckResult,
    UpdateDeferred,
    UpdateNotice,
    UpdateStatusView,
    release_target,
)
from raiker.app.installation import (
    UpdateStatus,
    detect_installation,
    read_last_check,
    record_check,
    update_status,
    workspace_schema_generation,
)
from raiker.app.new_version import LATER, is_due, put_off, recall, remember
from raiker.app.release import TARGETS
from raiker.app.update import UpdateError, version_key
from raiker.app.update_handoff import start_update_handoff
from raiker.app.updater import check_for_update
from raiker.runtime.authority.models import Principal

router = APIRouter()


class ApplyUpdateRequest(StrictRequest):
    confirm: bool = False


class UpdateNoticeRequest(StrictRequest):
    enabled: bool | None = None
    later_version: str | None = Field(default=None, max_length=32)


def _view(payload: dict[str, Any], workspace: str | Path) -> dict[str, Any]:
    """DEC-21 Updates — each recovery point says whether it could open this data.

    A build refuses a database a newer build shaped (``store_schema_newer``), so
    rolling back past a migration leaves the workspace locked until a backup
    from before that update is restored. Said per point: ``True`` it opens this
    data, ``False`` it would refuse it, ``None`` it is not known.
    """
    payload["targets"] = [release_target(target) for target in TARGETS]
    payload["last_check"] = read_last_check(workspace)
    payload["notify"] = recall(workspace).enabled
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

    A source checkout is answered without a request, so pressing the button on a development host is not a way to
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


def _offered(workspace: str | Path, status: UpdateStatus) -> str | None:
    """The newer version last heard of, from this answer or the recorded one."""
    if status.download is not None:
        return status.download.version
    # Only a signed copy with a channel records an offer it can install itself.
    if status.channel is None or not status.installation.signed:
        return None
    last = read_last_check(workspace) or {}
    version = last.get("available_version") if last.get("state") == "available" else None
    try:
        newer = version is not None and version_key(version) > version_key(status.installation.version)
    except (UpdateError, AttributeError):
        return None
    return version if newer else None


def _notice(workspace: str | Path, status: UpdateStatus) -> UpdateNotice:
    seen = recall(workspace)
    version = _offered(workspace, status)
    return {
        "enabled": seen.enabled,
        "version": version,
        "show": seen.enabled and version is not None and not put_off(seen, version),
        "download": cast(NewVersionView, asdict(status.download)) if status.download else None,
    }


@router.post("/api/host/update/notice")
async def update_notice(
    request: Request,
    _auth_data: tuple[ApiSession, Principal] = Depends(_auth),
) -> dict[str, Any]:
    """What the new-version pop-up shows, looking again when a day has passed."""
    workspace = _ws(request)
    seen = recall(workspace)
    local = update_status(workspace, installation=detect_installation())
    if seen.enabled and local.state != "source_checkout" and is_due(seen):
        checked = await asyncio.to_thread(check_for_update, workspace)
        # Offline, an offer already recorded still stands.
        if checked.state != "unreachable":
            record_check(workspace, checked)
        if checked.channel is not None and checked.installation.signed:
            reached = checked.state != "unreachable"
            remember(workspace, replace(recall(workspace), checked_at=checked.checked_at, reached=reached))
        local = update_status(workspace, installation=checked.installation)
    notice: UpdateNotice = _notice(workspace, local)
    return serialize_dto(notice)


@router.put("/api/host/update/notice")
async def set_update_notice(
    body: UpdateNoticeRequest,
    request: Request,
    _auth_data: tuple[ApiSession, Principal] = Depends(_auth),
) -> dict[str, Any]:
    """Turn the look-out on or off, or put one version off for a week."""
    workspace = _ws(request)
    seen = recall(workspace)
    if body.enabled is not None:
        seen = replace(seen, enabled=body.enabled)
    if body.later_version is not None:
        seen = replace(
            seen, later_version=body.later_version, later_until=(datetime.now(tz=UTC) + LATER).isoformat()
        )
    remember(workspace, seen)
    notice: UpdateNotice = _notice(workspace, update_status(workspace, installation=detect_installation()))
    return serialize_dto(notice)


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
        if checked.download is not None:
            by_hand = cast(
                UpdateApplyResult,
                _view(
                    {
                        "ok": False,
                        "updating": False,
                        "reason_code": "desktop_update_manual",
                        **checked.to_dict(),
                        "message": f"Download Raiker {checked.download.version} and install it over this copy.",
                    },
                    workspace,
                ),
            )
            return serialize_dto(by_hand)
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
                        **checked.to_dict(),
                        "message": (
                            f"This installation is updated by its own package. Download Raiker "
                            f"{checked.available.version} for this computer and install it; Raiker keeps running until then."
                        ),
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
                        **checked.to_dict(),
                        "message": "Raiker could not start the verified update helper.",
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
