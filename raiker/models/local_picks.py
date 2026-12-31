"""One named local model for this machine, from a short reviewed list.

``raiker/config/local-model-picks.json`` holds exact Ollama tags with the size
each one downloads. This module chooses one by memory and says what stands
between the owner and using it. It downloads nothing and selects nothing: the
owner's press starts the ordinary Ollama pull, and the ordinary selection route
makes the model the default.

:func:`choose` is arithmetic on facts already measured. :func:`current` also asks
the Ollama on this machine, over loopback only, which models it already has.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from pathlib import Path
from typing import Literal

from raiker.contracts.views import View

GIB = 1024**3
PROFILE_ID = "ollama-local-openai-compatible"
OLLAMA_ENDPOINT = "http://127.0.0.1:11434/v1"

#: An operating system reports a little less memory than is fitted, because
#: firmware and graphics keep some. Without this a 16 GB machine reads as 15.5
#: and is offered the model for an 8 GB one.
FITTED_MEMORY_SHARE = 0.9

#: Left free after the download, so a model never fills the disk Raiker's own
#: database is on.
FREE_AFTER_DOWNLOAD_BYTES = 2 * GIB

PickState = Literal["ready", "installed", "no_fit", "no_disk", "server_missing", "server_stopped"]


@dataclass(frozen=True)
class LocalPick(View):
    """One reviewed model: its exact tag, and what it needs."""

    model: str
    name: str
    parameters: str
    download_bytes: int
    min_memory_gb: int
    source: str


@dataclass(frozen=True)
class LocalPickView(View):
    """The recommendation for this machine, and the one thing to do next."""

    state: PickState
    pick: LocalPick | None
    profile_id: str
    #: The tag to use when the model is already here, which may be another
    #: packaging of the same model than the one recommended for download.
    installed_model: str | None
    memory_bytes: int | None
    free_bytes: int | None
    needed_bytes: int | None


@dataclass(frozen=True)
class _Entry:
    pick: LocalPick
    needs_acceleration: bool
    same_model: tuple[str, ...]


@lru_cache(maxsize=1)
def _entries() -> tuple[_Entry, ...]:
    raw = json.loads(files("raiker.config").joinpath("local-model-picks.json").read_text("utf-8"))
    entries = [
        _Entry(
            LocalPick(
                model=str(item["model"]),
                name=str(item["name"]),
                parameters=str(item["parameters"]),
                download_bytes=int(item["download_bytes"]),
                min_memory_gb=int(item["min_memory_gb"]),
                source=str(raw["source"]),
            ),
            bool(item["needs_acceleration"]),
            tuple(str(tag) for tag in item["same_model"]),
        )
        for item in raw["picks"]
    ]
    return tuple(sorted(entries, key=lambda entry: entry.pick.min_memory_gb))


def _choose(memory: int | None, acceleration: str) -> _Entry | None:
    if memory is None:
        return None
    fitting = [
        entry
        for entry in _entries()
        if memory >= entry.pick.min_memory_gb * GIB * FITTED_MEMORY_SHARE
        and (acceleration != "none" or not entry.needs_acceleration)
    ]
    return fitting[-1] if fitting else None


def choose(memory: int | None, acceleration: str) -> LocalPick | None:
    """The largest reviewed model this machine can run, or ``None``."""
    entry = _choose(memory, acceleration)
    return entry.pick if entry else None


def size_text(size: int) -> str:
    """Decimal gigabytes, as the model library states them."""
    return f"{size / 1e9:.1f} GB"


def ollama_models_dir() -> Path:
    """Where Ollama keeps models here, by its own setting and documented defaults."""
    configured = os.environ.get("OLLAMA_MODELS", "").strip()
    if configured:
        return Path(configured)
    service = Path("/usr/share/ollama/.ollama/models")
    if sys.platform.startswith("linux") and service.is_dir():
        return service
    return Path.home() / ".ollama" / "models"


def free_bytes(folder: Path) -> int | None:
    """Free space on the disk that holds ``folder``, which may not exist yet."""
    while not folder.exists() and folder.parent != folder:
        folder = folder.parent
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def current() -> LocalPickView:
    """The recommendation for this machine right now."""
    from raiker.app.system_check import detect_acceleration, installed_runtimes, total_memory_bytes
    from raiker.models import local_service

    memory = total_memory_bytes()
    entry = _choose(memory, detect_acceleration()[0])
    if entry is None:
        return LocalPickView("no_fit", None, PROFILE_ID, None, memory, None, None)
    free = free_bytes(ollama_models_dir())
    needed = entry.pick.download_bytes + FREE_AFTER_DOWNLOAD_BYTES

    def answer(state: PickState, installed: str | None = None) -> LocalPickView:
        return LocalPickView(state, entry.pick, PROFILE_ID, installed, memory, free, needed)

    service = local_service.liveness("ollama", OLLAMA_ENDPOINT, force=True)
    running = service is not None and service.running
    if service is not None and running:
        here = next(
            (tag for tag in (entry.pick.model, *entry.same_model) if tag in service.models), None
        )
        if here is not None:
            return answer("installed", here)
    elif any(item["runtime"] == "ollama" and item["present"] for item in installed_runtimes()):
        # The model may already be here, which only a running Ollama can say, so
        # this comes before any claim about disk space.
        return answer("server_stopped")
    if free is not None and free < needed:
        return answer("no_disk")
    return answer("ready" if running else "server_missing")
