# SPDX-License-Identifier: Apache-2.0
"""The oldest macOS Raiker runs on, and proof that a built app keeps to it.

Every program and library inside an app names the oldest macOS it was built for.
The app itself names one too, and macOS believes that one: an app that says 12
and carries a library built for 13 is offered to a Mac it then fails on. So the
number is stated once, here, and :func:`too_new` reads the built app to show that
nothing inside it needs more. `scripts/build_desktop_app.py` refuses to publish
an app that fails it.

The files are read directly, so the check needs no Apple tools and its tests run
anywhere.
"""

from __future__ import annotations

import os
import platform
import plistlib
import struct
from collections.abc import Iterator
from pathlib import Path

#: Stated for owners in README.md, docs/guide and desktop/electron-builder.yml;
#: tests/test_macos_minimum.py fails if they disagree.
MACOS_MINIMUM = (26, 0)

_THIN = {b"\xcf\xfa\xed\xfe": ("<", 32), b"\xce\xfa\xed\xfe": ("<", 28)}
_FAT = {b"\xca\xfe\xba\xbe": (">5I", 8), b"\xca\xfe\xba\xbf": (">2I2Q2I", 8)}
_VERSION_MIN_MACOS, _BUILD_VERSION, _MACOS = 0x24, 0x32, 1

Version = tuple[int, int]


def parse(version: str) -> Version | None:
    """``"26.2.1"`` as ``(26, 2)``. A program built with an older Xcode is told
    that macOS 26 is 16, a number macOS never had."""
    numbers = version.split(".")
    if not numbers[0].isdigit():
        return None
    major = int(numbers[0])
    minor = int(numbers[1]) if len(numbers) > 1 and numbers[1].isdigit() else 0
    return (26 if major == 16 else major, minor)


def running() -> Version | None:
    """This Mac's version, or ``None`` when it cannot be read."""
    return parse(platform.mac_ver()[0])


def named(version: Version) -> str:
    return f"{version[0]}" if version[1] == 0 else f"{version[0]}.{version[1]}"


def bundle_minimum(bundle: Path) -> Version | None:
    """The oldest macOS an application says it opens on."""
    try:
        stated = plistlib.loads((bundle / "Contents" / "Info.plist").read_bytes()).get("LSMinimumSystemVersion")
    except (OSError, ValueError, plistlib.InvalidFileException):
        return None
    return parse(stated) if isinstance(stated, str) else None


def binary_minimum(path: Path) -> Version | None:
    """The oldest macOS one program or library was built for; ``None`` for any other file."""
    with path.open("rb") as handle:
        magic = handle.read(4)
        if magic in _THIN:
            return _slice(path.read_bytes(), 0)
        if magic not in _FAT:
            return None
        data = path.read_bytes()
    layout, start = _FAT[magic]
    count = struct.unpack_from(">I", data, 4)[0]
    # A Java class file starts with the same four bytes; its "count" is a version.
    if count > 16:
        return None
    size = struct.calcsize(layout)
    found = [_slice(data, struct.unpack_from(layout, data, start + index * size)[2]) for index in range(count)]
    return max((version for version in found if version is not None), default=None)


def _slice(data: bytes, base: int) -> Version | None:
    known = _THIN.get(data[base:base + 4])
    if known is None:
        return None
    order, header = known
    count = struct.unpack_from(order + "I", data, base + 16)[0]
    at = base + header
    for _ in range(count):
        command, size = struct.unpack_from(order + "2I", data, at)
        if command == _BUILD_VERSION:
            system, minimum = struct.unpack_from(order + "2I", data, at + 8)
            if system == _MACOS:
                return (minimum >> 16, minimum >> 8 & 0xFF)
        elif command == _VERSION_MIN_MACOS:
            minimum = struct.unpack_from(order + "I", data, at + 8)[0]
            return (minimum >> 16, minimum >> 8 & 0xFF)
        at += size
    return None


def binaries(root: Path) -> Iterator[tuple[Path, Version]]:
    for folder, _folders, names in os.walk(root):
        for name in sorted(names):
            path = Path(folder, name)
            if path.is_symlink() or not path.is_file():
                continue
            minimum = binary_minimum(path)
            if minimum is not None:
                yield path, minimum


def too_new(root: Path, allowed: Version = MACOS_MINIMUM) -> list[tuple[Path, Version]]:
    """Files under *root* that need a newer macOS than *allowed*, newest first."""
    found = [(path, minimum) for path, minimum in binaries(root) if minimum > allowed]
    return sorted(found, key=lambda item: (item[1], str(item[0])), reverse=True)


def check_app(app: Path) -> list[str]:
    """What stops *app* from being published for :data:`MACOS_MINIMUM`, in plain lines."""
    problems = []
    stated = bundle_minimum(app)
    if stated != MACOS_MINIMUM:
        problems.append(f"{app.name} says it needs macOS {named(stated) if stated else 'nothing'}, not {named(MACOS_MINIMUM)}")
    if not any(True for _ in binaries(app)):
        problems.append(f"no program was found in {app}")
    problems += [f"{path.relative_to(app).as_posix()} needs macOS {named(minimum)}" for path, minimum in too_new(app)]
    return problems
