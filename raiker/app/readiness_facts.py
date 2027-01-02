"""What works on this computer, each with the page that fixes it.

One list for Health's *What Raiker can do here*, first run's *Set up on this
machine* and ``raiker doctor``: the model, local models, disk and memory, command
sandbox, backups, embedding model, voice, images, messaging, updates and the
always-on host. An optional part that is not set up is ``info``, not a problem. Each
fact is read from the same function its own settings endpoint calls; this module
only turns each answer into one line. A fact that could not be read is
``unknown``, never a pass. Every read is local; nothing here contacts a network.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from raiker.api.wire.models import ReadinessFact

FactState = Literal["ok", "warn", "fail", "info", "unknown"]

#: A backup older than this is stale enough to say so.
BACKUP_STALE_DAYS = 7
UNREAD = "Could not be read."


def _fact(base: Mapping[str, str], state: FactState, detail: str) -> ReadinessFact:
    return {
        "id": base["id"],
        "label": base["label"],
        "state": state,
        "detail": detail,
        "href": base["href"],
        "link_label": base["link_label"],
    }


def sandbox_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {
        "id": "sandbox",
        "label": "Command sandbox",
        "href": "#/settings?tab=advanced&kind=runtime",
        "link_label": "Command sandbox",
    }
    if view is None or not isinstance(view.get("applies"), bool):
        return _fact(base, "unknown", UNREAD)
    if not view["applies"]:
        native = view.get("native_ready")
        if native is False:
            command = view.get("native_install_command")
            return _fact(
                base,
                "fail",
                f"Bubblewrap is not installed. Run: {command}"
                if command
                else "Bubblewrap is not installed; install the bubblewrap package.",
            )
        if view.get("enforced") is False:
            # Bubblewrap alone is not the boundary: Raiker's own runner builds it,
            # and the installation Check fails without one. Say the same here.
            if view.get("macos_runner_path"):
                return _fact(
                    base,
                    "fail",
                    "The macOS sandbox did not pass its checks, so commands are refused. "
                    "Settings → Advanced → Runtime has the details.",
                )
            if native is None:
                return _fact(base, "fail", "Raiker's command runner is not available, so commands are refused.")
            return _fact(base, "fail", "Bubblewrap is installed, but Raiker's command runner is missing, so commands are refused.")
        if native is None:
            state: FactState = "ok" if view.get("enforced") else "info"
            return _fact(base, state, "This system's own sandbox runs commands.")
        return _fact(base, "ok", "Bubblewrap runs commands.")
    if view.get("windows_backend") == "wsl":
        if view.get("wsl_configured"):
            return _fact(base, "ok", "Commands run in Raiker's WSL2 distribution.")
        missing = list(view.get("wsl_missing") or [])
        if missing == ["runner_current"]:
            return _fact(base, "fail", "WSL2 has another version's command runner, so commands are refused. Update WSL2.")
        suffix = f" (missing: {', '.join(missing)})" if missing else ""
        return _fact(base, "fail", f"WSL2 is chosen but not set up{suffix}.")
    return _fact(
        base,
        "fail",
        "The restricted account is chosen and is refused; choose WSL2."
        if view.get("wsl_configured")
        else "No command sandbox is set up, so commands are refused. Set up WSL2.",
    )


def _parse(stamp: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def backup_fact(view: Mapping[str, Any] | None, now: datetime) -> ReadinessFact:
    base = {
        "id": "backups",
        "label": "Backups",
        "href": "#/settings?tab=backups",
        "link_label": "Backups",
    }
    if view is None or not isinstance(view.get("backups"), list):
        return _fact(base, "unknown", UNREAD)
    backups = sorted(view["backups"], key=lambda b: str(b.get("created_at", "")), reverse=True)
    if not backups:
        return _fact(base, "warn", "No backup has been made.")
    latest = backups[0]
    created = _parse(str(latest.get("created_at", "")))
    age = (now - created).days if created else 0
    when = "today" if age <= 0 else "yesterday" if age == 1 else f"{age} days ago"
    if not latest.get("verified_at"):
        return _fact(base, "warn", f"Last backup {when} was not verified.")
    if age > BACKUP_STALE_DAYS:
        return _fact(base, "warn", f"Last verified backup was {when}.")
    return _fact(base, "ok", f"Last verified backup {when}.")


def embedding_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    # Memory's Recall backend rule: meaning only when the backend in use is
    # semantic and a question can be embedded into it.
    base = {
        "id": "embedding",
        "label": "Search by meaning",
        "href": "#/memory?tab=controls",
        "link_label": "Memory controls",
    }
    if view is None or not isinstance(view.get("embedding_providers"), list):
        return _fact(base, "unknown", UNREAD)
    retrieval = view.get("retrieval")
    if not retrieval or not retrieval.get("semantic"):
        providers = view["embedding_providers"]
        offer = providers[0].get("model") if providers else None
        return _fact(
            base,
            "warn",
            f"Recall matches words only. {offer} is available to build a meaning-based index."
            if offer
            else "Recall matches words only; no embedding model is available.",
        )
    if retrieval.get("query_embeddable") is False:
        return _fact(
            base,
            "warn",
            f"Stored in {retrieval.get('model')}, but questions are not embedded yet, so recall still matches words.",
        )
    waiting = int(view.get("unindexed_memories") or 0) + int(view.get("unindexed_file_chunks") or 0)
    if waiting > 0:
        return _fact(base, "info", f"{retrieval.get('model')} · {waiting} waiting to be indexed.")
    return _fact(base, "ok", f"{retrieval.get('model')} · everything indexed.")


def voice_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {"id": "voice", "label": "Voice", "href": "#/settings?tab=voice", "link_label": "Voice"}
    listening = (view or {}).get("listening")
    if not listening:
        return _fact(base, "unknown", UNREAD)
    state = listening.get("state")
    if state == "off":
        return _fact(base, "info", "Off. Optional.")
    if state == "not_installed":
        return _fact(base, "info", "Not installed. Optional.")
    if state == "unavailable":
        return _fact(base, "warn", "Turned on but not available on this machine.")
    return _fact(base, "ok", "Ready." if state == "ready" else "Installed; starts when used.")


def update_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {
        "id": "updates",
        "label": "Updates",
        "href": "#/settings?tab=updates",
        "link_label": "Updates",
    }
    if view is None or not isinstance(view.get("state"), str):
        return _fact(base, "unknown", UNREAD)
    state: FactState = (
        "ok"
        if view["state"] == "up_to_date"
        else "warn"
        if view["state"] in {"available", "unreachable"}
        else "info"
    )
    return _fact(base, state, str(view.get("message") or ""))


def host_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {
        "id": "always-on",
        "label": "Always-on host",
        "href": "#/settings?tab=updates",
        "link_label": "Settings",
    }
    service = (view or {}).get("service")
    if not service:
        return _fact(base, "unknown", UNREAD)
    if not service.get("supported"):
        return _fact(base, "info", "Starting with this computer is not supported here.")
    if (view or {}).get("paused"):
        return _fact(base, "warn", "Paused; scheduled work waits.")
    if service.get("registered"):
        return _fact(base, "ok", f"Starts with this computer ({service.get('label')}).")
    return _fact(base, "info", "Runs only while Raiker is open. Optional.")


def model_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {"id": "model", "label": "Model", "href": "#/models", "link_label": "Models"}
    if view is None or not isinstance(view.get("profiles"), list):
        return _fact(base, "unknown", UNREAD)
    current = view.get("current_model")
    if not current:
        return _fact(
            base,
            "fail",
            "No model is chosen, so Chat cannot answer. Choose one."
            if view["profiles"]
            else "No provider is connected, so Chat cannot answer. Add one.",
        )
    return _fact(base, "ok", f"{current} answers.")


def _reachable(profile: Mapping[str, Any]) -> bool:
    """Whether this provider can be asked at all, as Design decides it (`isReachableProfile`)."""
    if profile.get("connection_configured"):
        return True
    return not profile.get("off_machine") and bool(profile.get("configured") or profile.get("provider_detected"))


def _provider_names(profiles: list[Mapping[str, Any]]) -> str:
    from raiker.models.registry import ModelProfileRegistry  # noqa: PLC0415

    named = ModelProfileRegistry.load().provider_display_name
    return ", ".join(dict.fromkeys(named(str(profile.get("provider"))) for profile in profiles))


def local_models_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {"id": "local-models", "label": "Models on this computer", "href": "#/models", "link_label": "Models"}
    if view is None or not isinstance(view.get("profiles"), list):
        return _fact(base, "unknown", UNREAD)
    local = [p for p in view["profiles"] if p.get("endpoint_kind") == "local_machine" and _reachable(p)]
    if not local:
        return _fact(base, "info", "Not set up. Optional.")
    ready = [p for p in local if p.get("ready")]
    if ready:
        return _fact(base, "ok", f"{_provider_names(ready)} ready.")
    if all(p.get("provider_running") is False for p in local):
        return _fact(base, "info", f"{_provider_names(local)} found, but not running. Start it to use a local model.")
    return _fact(base, "info", f"{_provider_names(local)} found. Choose and test a model to use it.")


def images_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {"id": "images", "label": "Image generation", "href": "#/models", "link_label": "Models"}
    if view is None or not isinstance(view.get("profiles"), list):
        return _fact(base, "unknown", UNREAD)
    able = [p for p in view["profiles"] if p.get("image_models") and _reachable(p)]
    if not able:
        return _fact(base, "info", "No connected provider makes images. Optional.")
    return _fact(base, "ok", f"{_provider_names(able)} can make images.")


def messaging_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    base = {
        "id": "messaging",
        "label": "Messaging",
        "href": "#/connections?tab=channels",
        "link_label": "Messaging",
    }
    if view is None or not isinstance(view.get("profiles"), list) or view.get("error"):
        return _fact(base, "unknown", UNREAD)
    linked = [row for row in view["profiles"] if row.get("linked")]
    if not linked:
        return _fact(base, "info", "No app is linked. Optional.")

    def names(rows: list[Mapping[str, Any]]) -> str:
        return ", ".join(str(row.get("display_name")) for row in rows)

    on = [row for row in linked if row.get("enabled") and not row.get("paused")]
    if not on:
        return _fact(base, "info", f"{names(linked)} linked, but turned off.")
    # Only the running host listens; read from anywhere else, a listener is "off".
    stuck = [row for row in on if (row.get("listener") or {}).get("state") in {"waiting", "unreachable"}]
    if stuck:
        return _fact(base, "warn", f"{names(stuck)} cannot receive messages. Open Messaging to see why.")
    return _fact(base, "ok", f"{names(on)} on.")


def machine_fact(view: Mapping[str, Any] | None) -> ReadinessFact:
    # Memory and free storage, as first run measured them on this host.
    base = {
        "id": "disk-memory",
        "label": "Disk and memory",
        "href": "#/observe?tab=overview&repair=machine",
        "link_label": "This machine",
    }
    if view is None or not isinstance(view.get("checks"), list):
        return _fact(base, "unknown", UNREAD)
    rows = [c for c in view["checks"] if c.get("id") in {"memory", "storage"}]
    if not rows:
        return _fact(base, "unknown", UNREAD)
    states = {c.get("state") for c in rows}
    worst: FactState = "fail" if "fail" in states else "warn" if "warn" in states else "ok"
    parts = []
    for c in rows:
        line = f"{c.get('label')}: {c.get('detail')}"
        if c.get("state") in {"fail", "warn"} and c.get("remedy"):
            line += f". {c['remedy']}"
        parts.append(line)
    return _fact(base, worst, " · ".join(parts))


def readiness_facts(sources: Mapping[str, Any], now: datetime | None = None) -> list[ReadinessFact]:
    """The facts, what Raiker cannot work without first."""
    moment = now or datetime.now(UTC)
    return [
        model_fact(sources.get("models")),
        local_models_fact(sources.get("models")),
        machine_fact(sources.get("system")),
        sandbox_fact(sources.get("sandbox")),
        backup_fact(sources.get("backups"), moment),
        embedding_fact(sources.get("memory")),
        voice_fact(sources.get("voice")),
        images_fact(sources.get("models")),
        messaging_fact(sources.get("channels")),
        update_fact(sources.get("update")),
        host_fact(sources.get("host")),
    ]


def _read(reader: Callable[[], Any]) -> Any:
    """A source that fails to read becomes ``None`` — its fact says *not read*."""
    from raiker.api.schemas import serialize_dto  # noqa: PLC0415

    try:
        value = reader()
        return None if value is None else serialize_dto(value)
    except Exception:  # noqa: BLE001 - one unreadable source must not hide the others.
        return None


def gather_sources(
    workspace_root: str | Path,
    *,
    principal_id: str | None = None,
    include_voice: bool = True,
    port: int | None = None,
) -> dict[str, Any]:
    """Read each fact's source from the workspace, the way its endpoint does."""
    workspace = Path(workspace_root)

    def owner() -> str | None:
        if principal_id:
            return principal_id
        from raiker.storage.sqlite import SQLiteStore  # noqa: PLC0415

        return SQLiteStore(workspace).original_account_principal_id()

    def service() -> Any:
        from raiker.control.dashboard import DashboardService  # noqa: PLC0415

        return DashboardService(workspace)

    def sandbox() -> Any:
        from raiker.api.routes_commands import sandbox_view  # noqa: PLC0415
        from raiker.execution.commands.sandbox_backend import load_windows_backend  # noqa: PLC0415

        return sandbox_view(workspace, load_windows_backend(workspace))

    def system() -> Any:
        from raiker.app.system_check import system_readiness  # noqa: PLC0415

        return system_readiness(workspace)

    def update() -> Any:
        from raiker.app.installation import detect_installation, update_status  # noqa: PLC0415

        return update_status(workspace, installation=detect_installation()).to_dict()

    def host() -> Any:
        from raiker.app.host import HostControl  # noqa: PLC0415
        from raiker.app.service import registration  # noqa: PLC0415

        control = HostControl(workspace)
        saved = control.record().get("port")
        chosen = port if port is not None else saved if isinstance(saved, int) else 8765
        view = control.status().to_dict()
        view["service"] = registration(workspace, port=chosen).to_dict()
        return view

    def channels() -> Any:
        who = owner()
        return service().list_channels(who) if who else {"profiles": []}

    def voice() -> Any:
        from raiker.voice.service import VoiceService  # noqa: PLC0415

        who = owner()
        return VoiceService(workspace, who).status() if who else None

    readers: dict[str, Callable[[], Any]] = {
        "models": lambda: service().get_models(owner()),
        "system": system,
        "sandbox": sandbox,
        "backups": lambda: service().list_backups(),
        "memory": lambda: service().get_memory_settings(owner()),
        "channels": channels,
        "voice": voice if include_voice else lambda: None,
        "update": update,
        "host": host,
    }
    # Side by side: measuring the command sandbox starts it, which takes as long
    # as everything else here together.
    with ThreadPoolExecutor(max_workers=4) as pool:
        waiting = {name: pool.submit(_read, reader) for name, reader in readers.items()}
        return {name: answer.result() for name, answer in waiting.items()}
