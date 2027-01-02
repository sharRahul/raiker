"""Run a workspace-installed Z-Image-Turbo checkpoint using the native worker."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

PROFILE_ID = "stable-diffusion-cpp-local"
PROVIDER = "stable-diffusion.cpp"
MODEL = "Z-Image-Turbo"
DEFAULT_SIZE = "1024x1024"
_COMPONENTS = (
    "sd-cli",
    "libstable-diffusion.dylib",
    "z_image_turbo-Q3_K.gguf",
    "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
    "ae.safetensors",
)
_SANDBOX = Path("/usr/bin/sandbox-exec")
_NO_NETWORK = "(version 1) (allow default) (deny network*)"
_TIME_LIMIT_SECONDS = 300.0
#: How often a running worker checks whether its owner has pressed stop.
_STOP_CHECK_SECONDS = 0.25
#: How long a worker asked to end may take before it is killed.
_STOP_GRACE_SECONDS = 5.0


class LocalImageError(ValueError):
    """The local image worker did not produce an asset."""


@dataclass(frozen=True, eq=False)
class LiveImage:
    """One image being drawn in this process, and the flag that ends it."""

    workspace: str
    owner_principal_id: str
    _stop: threading.Event = field(default_factory=threading.Event)

    def stop(self) -> None:
        self._stop.set()

    @property
    def stop_requested(self) -> bool:
        return self._stop.is_set()


_LOCK = threading.Lock()
_LIVE: list[LiveImage] = []


@contextmanager
def _live_image(workspace: str | Path, owner_principal_id: str) -> Iterator[LiveImage]:
    image = LiveImage(str(Path(workspace).resolve()), owner_principal_id)
    with _LOCK:
        _LIVE.append(image)
    try:
        yield image
    finally:
        with _LOCK:
            _LIVE.remove(image)


def live_images(workspace: str | Path) -> list[LiveImage]:
    """Every image being drawn for *workspace*, oldest first."""
    key = str(Path(workspace).resolve())
    with _LOCK:
        return [image for image in _LIVE if image.workspace == key]


def _end(process: subprocess.Popen[bytes]) -> None:
    process.terminate()
    try:
        process.wait(timeout=_STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _run(args: list[str], directory: str, image: LiveImage) -> None:
    """Run the worker to its end, the owner's stop or the time limit."""
    deadline = time.monotonic() + _TIME_LIMIT_SECONDS
    try:
        process = subprocess.Popen(
            args, cwd=directory, env={"PATH": "/usr/bin:/bin", "TMPDIR": directory},
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
    except OSError:
        raise LocalImageError("local_image_runtime_failed") from None
    try:
        while process.poll() is None:
            if image.stop_requested:
                raise LocalImageError("local_image_stopped")
            if time.monotonic() >= deadline:
                raise LocalImageError("local_image_runtime_timed_out")
            try:
                process.wait(timeout=_STOP_CHECK_SECONDS)
            except subprocess.TimeoutExpired:
                continue
    finally:
        if process.poll() is None:
            _end(process)
    if process.returncode != 0:
        raise LocalImageError("local_image_runtime_failed")


def runtime_root(workspace: str | Path) -> Path:
    return Path(workspace) / "runtimes" / "stable-diffusion.cpp"


def installed(workspace: str | Path) -> bool:
    root = runtime_root(workspace)
    return (
        sys.platform == "darwin"
        and _SANDBOX.is_file()
        and all((root / component).is_file() for component in _COMPONENTS)
        and os.access(root / "sd-cli", os.X_OK)
    )


def generate(
    workspace: str | Path, prompt: str, *, max_bytes: int, owner_principal_id: str
) -> bytes:
    if not installed(workspace):
        raise LocalImageError("local_image_runtime_missing")
    root = runtime_root(workspace).resolve()
    with (
        _live_image(workspace, owner_principal_id) as image,
        tempfile.TemporaryDirectory(prefix="generation-", dir=root) as directory,
    ):
        output = Path(directory) / "image.png"
        args = [
            str(_SANDBOX), "-p", _NO_NETWORK, str(root / "sd-cli"),
            "--diffusion-model", str(root / _COMPONENTS[2]),
            "--llm", str(root / _COMPONENTS[3]),
            "--vae", str(root / _COMPONENTS[4]),
            "--cfg-scale", "1.0", "--steps", "8", "-W", "1024", "-H", "1024",
            "--offload-to-cpu", "-o", str(output), "-p", prompt,
        ]
        _run(args, directory, image)
        try:
            if output.stat().st_size > max_bytes:
                raise LocalImageError("image_too_large")
            with Image.open(output, formats=["PNG"]) as picture:
                if picture.size != (1024, 1024):
                    raise LocalImageError("local_image_invalid_dimensions")
                picture.verify()
            return output.read_bytes()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise LocalImageError("local_image_invalid_png") from None
