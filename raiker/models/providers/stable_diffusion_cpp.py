"""Run a workspace-installed Z-Image-Turbo checkpoint using the native worker."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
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


class LocalImageError(ValueError):
    """The local image worker did not produce an asset."""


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


def generate(workspace: str | Path, prompt: str, *, max_bytes: int) -> bytes:
    if not installed(workspace):
        raise LocalImageError("local_image_runtime_missing")
    root = runtime_root(workspace).resolve()
    with tempfile.TemporaryDirectory(prefix="generation-", dir=root) as directory:
        output = Path(directory) / "image.png"
        args = [
            str(_SANDBOX), "-p", _NO_NETWORK, str(root / "sd-cli"),
            "--diffusion-model", str(root / _COMPONENTS[2]),
            "--llm", str(root / _COMPONENTS[3]),
            "--vae", str(root / _COMPONENTS[4]),
            "--cfg-scale", "1.0", "--steps", "8", "-W", "1024", "-H", "1024",
            "--offload-to-cpu", "-o", str(output), "-p", prompt,
        ]
        try:
            subprocess.run(
                args, cwd=directory, env={"PATH": "/usr/bin:/bin", "TMPDIR": directory},
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=300, check=True,
            )
        except subprocess.TimeoutExpired:
            raise LocalImageError("local_image_runtime_timed_out") from None
        except (OSError, subprocess.CalledProcessError):
            raise LocalImageError("local_image_runtime_failed") from None
        try:
            if output.stat().st_size > max_bytes:
                raise LocalImageError("image_too_large")
            with Image.open(output, formats=["PNG"]) as image:
                if image.size != (1024, 1024):
                    raise LocalImageError("local_image_invalid_dimensions")
                image.verify()
            return output.read_bytes()
        except (OSError, SyntaxError, Image.DecompressionBombError):
            raise LocalImageError("local_image_invalid_png") from None
