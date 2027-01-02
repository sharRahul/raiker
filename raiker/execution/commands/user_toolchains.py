"""Interpreters installed in the owner's home by a toolchain manager.

The sandbox never mounts the owner's home: a home folder holds keys, tokens and
mail. That rule refused every interpreter uv, pyenv, nvm, mise or asdf put
there, so an MCP server written for a uv-managed Python failed its Test with
*its program was not found* (2026-11-19; again on the Windows test PC on
2026-11-25), though the owner could run it in a terminal.

The home stays out of reach. What changes is that one **install** inside a
recognised manager's store can be reached, read-only:

* Only the narrowest folder: the single version folder directly below a known
  store (``~/.local/share/uv/python/cpython-3.12.8-linux-x86_64-gnu``), never
  the store, the manager's own folder or the home.
* Only a folder holding no credential-shaped file anywhere inside it
  (``.npmrc``, ``credentials*``, ``.netrc``, ``*.pem``, ``id_*`` …), and no link
  that leaves it. A global ``npmrc`` with an auth token, for example, keeps that
  Node install refused. Files every Python ships under such a name are known by
  their exact place (``_ships_with_python``), never by name alone.
* Only under its own name. uv links ``cpython-3.12-…`` to the exact version
  beside it; that link is followed (``real_install``), and no other is.
* On Linux the folder is mounted read-only by the boundary (``toolchain_mounts``).
  On Windows and macOS, where the boundary opens nothing in the owner's
  profile for an interpreter, the install is copied once into Raiker's toolchain
  cache inside the sandbox's own base and run from there: nothing in the
  owner's profile is re-permissioned.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path

#: Stores relative to the home folder; each child is one install.
_STORES: tuple[tuple[str, ...], ...] = (
    (".local", "share", "uv", "python"),
    ("AppData", "Roaming", "uv", "python"),
    ("Library", "Application Support", "uv", "python"),
    (".pyenv", "versions"),
    (".pyenv", "pyenv-win", "versions"),
    (".nvm", "versions", "node"),
    ("AppData", "Roaming", "nvm"),
    (".local", "share", "mise", "installs", "python"),
    (".local", "share", "mise", "installs", "node"),
    (".asdf", "installs", "python"),
    (".asdf", "installs", "nodejs"),
    (".volta", "tools", "image", "node"),
)

#: File names that hold, or usually hold, a secret.
_SECRET_NAMES = frozenset(
    {".npmrc", "npmrc", ".netrc", ".pypirc", "pip.conf", "pip.ini", ".git-credentials", ".env"}
)
_SECRET_PREFIXES = ("credentials", "id_rsa", "id_ed25519", "id_ecdsa", "secrets")
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".kdbx")

#: The standard library's folder in an install: ``lib/python3.12`` (``3.13t`` when
#: free-threaded), or ``Lib`` on Windows.
_STDLIB = r"(?:lib/python3\.\d+t?|Lib)"
#: The ``secrets`` module and its compiled copies, and nothing beside them.
_SECRETS_MODULE = re.compile(
    _STDLIB + r"/(?:secrets\.py|__pycache__/secrets\.cpython-3\d+t?(?:\.opt-[12])?\.pyc)"
)
#: The public certificate list pip carries.
_PIP_CERTIFICATES = re.compile(_STDLIB + r"/site-packages/pip/_vendor/certifi/cacert\.pem")
#: The published keys Python's own test suite uses (pyenv keeps the tests).
_PYTHON_TEST_KEYS = re.compile(_STDLIB + r"/test/(?:certdata/)?[^/]+\.(?:pem|key)")

#: An install larger than this is not copied (Windows and macOS).
COPY_LIMIT_BYTES = 1024 * 1024 * 1024


def _home() -> Path:
    return Path.home().resolve()


def install_prefix(interpreter: Path, home: Path | None = None) -> Path | None:
    """The one install folder below a recognised store that holds *interpreter*."""
    base = (home or _home()).resolve()
    target = Path(os.path.abspath(interpreter))
    for store in _STORES:
        root = base.joinpath(*store)
        try:
            relative = target.relative_to(root)
        except ValueError:
            continue
        if len(relative.parts) < 2 or relative.parts[0] in {".", ".."}:
            return None
        return root / relative.parts[0]
    return None


def real_install(interpreter: Path, home: Path | None = None) -> Path:
    """*interpreter* by its install's own name, when the store names it by a link.

    Only a link from one install to another directly in the same store is
    followed. Anything else is returned as it was, for the checks to refuse.
    """
    prefix = install_prefix(interpreter, home)
    if prefix is None or not prefix.is_symlink():
        return interpreter
    target = prefix.resolve()
    if target.parent != prefix.parent.resolve() or not target.is_dir():
        return interpreter
    relative = Path(os.path.abspath(interpreter)).relative_to(prefix)
    return prefix.parent / target.name / relative


def _ships_with_python(path: Path, prefix: Path) -> bool:
    """Whether a credential-shaped name is a file Python itself installs there."""
    relative = path.relative_to(prefix).as_posix()
    if _SECRETS_MODULE.fullmatch(relative) or _PYTHON_TEST_KEYS.fullmatch(relative):
        return not path.is_symlink() and path.is_file()
    if not _PIP_CERTIFICATES.fullmatch(relative) or path.is_symlink():
        return False
    try:
        return b"PRIVATE KEY" not in path.read_bytes()
    except OSError:
        return False


def _walk(prefix: Path) -> Iterator[Path]:
    for directory, folders, files in os.walk(prefix, followlinks=False):
        here = Path(directory)
        for name in (*folders, *files):
            yield here / name


def refusal(prefix: Path) -> str | None:
    """Why *prefix* may not be reached, or ``None`` when it may."""
    if not prefix.is_dir() or prefix.is_symlink():
        return "user_toolchain_not_a_folder"
    resolved = prefix.resolve()
    for path in _walk(prefix):
        name = path.name.lower()
        credential_shaped = (
            name in _SECRET_NAMES
            or name.startswith(_SECRET_PREFIXES)
            or name.endswith(_SECRET_SUFFIXES)
        )
        if credential_shaped and not _ships_with_python(path, prefix):
            return "user_toolchain_holds_credentials"
        if path.is_symlink():
            try:
                destination = path.resolve()
            except OSError:
                return "user_toolchain_link_unreadable"
            if destination != resolved and resolved not in destination.parents:
                return "user_toolchain_link_leaves_install"
    return None


def reachable_prefix(interpreter: Path, home: Path | None = None) -> Path | None:
    """The install folder of a home interpreter the sandbox may reach, if any."""
    prefix = install_prefix(interpreter, home)
    if prefix is None or refusal(prefix) is not None:
        return None
    return prefix


def needs_copy() -> bool:
    """Whether the boundary runs a copy rather than opening the install itself."""
    return not sys.platform.startswith("linux")


def cached_copy(prefix: Path, cache_root: Path) -> Path:
    """*prefix* copied once into *cache_root*, keyed by its path and contents' sizes.

    A changed install (an upgrade in place) gets a new key, so a stale copy is
    never run. The copy is built beside its final name and renamed into place.
    """
    total = 0
    fingerprint = hashlib.sha256(str(prefix).encode("utf-8"))
    for path in sorted(_walk(prefix)):
        if path.is_file() and not path.is_symlink():
            size = path.stat().st_size
            total += size
            fingerprint.update(f"{path.relative_to(prefix).as_posix()}:{size}\n".encode())
    if total > COPY_LIMIT_BYTES:
        raise OSError("user_toolchain_too_large")
    destination = cache_root / f"{prefix.name}-{fingerprint.hexdigest()[:16]}"
    if destination.is_dir():
        return destination
    cache_root.mkdir(parents=True, exist_ok=True)
    staging = cache_root / f".{destination.name}.partial"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    shutil.copytree(prefix, staging, symlinks=True)
    try:
        staging.rename(destination)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)
        if not destination.is_dir():
            raise
    return destination
