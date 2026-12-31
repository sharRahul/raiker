"""The oldest supported macOS is stated once, and a built app is proved to keep to it."""

from __future__ import annotations

import plistlib
import re
import struct
from pathlib import Path

import pytest
import yaml

from raiker.app import desktop_update, system_check
from raiker.app.desktop_release import DESKTOP_TARGETS_BY_ID
from raiker.app.desktop_update import DesktopInstall, apply_desktop_update
from raiker.app.macos_minimum import MACOS_MINIMUM, binary_minimum, check_app, named, parse, too_new
from raiker.app.update import UpdateError

ROOT = Path(__file__).resolve().parents[1]


def _macho(minimum: tuple[int, int], *, command: int = 0x32, system: int = 1) -> bytes:
    """A program header with one unrelated load command before the version."""
    version = minimum[0] << 16 | minimum[1] << 8
    body = struct.pack("<4I", 0x1B, 16, 0, 0)
    body += struct.pack("<6I", command, 24, system, version, 0, 0) if command == 0x32 else struct.pack("<4I", command, 16, version, 0)
    return b"\xcf\xfa\xed\xfe" + struct.pack("<7I", 0x0100000C, 0, 2, 2, len(body), 0, 0) + body


def _fat(*slices: bytes) -> bytes:
    offset, table, data = 4096, b"", b""
    for each in slices:
        table += struct.pack(">5I", 0x0100000C, 0, offset + len(data), len(each), 12)
        data += each
    return (b"\xca\xfe\xba\xbe" + struct.pack(">I", len(slices)) + table).ljust(offset, b"\0") + data


def _app(folder: Path, stated: str = named(MACOS_MINIMUM) + ".0") -> Path:
    app = folder / "Raiker.app"
    (app / "Contents/MacOS").mkdir(parents=True)
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"LSMinimumSystemVersion": stated}))
    (app / "Contents/MacOS/Raiker").write_bytes(_macho((11, 0)))
    return app


def test_the_minimum_is_read_from_every_kind_of_program(tmp_path: Path) -> None:
    program = tmp_path / "program"
    for data, expected in (
        (_macho((13, 0)), (13, 0)),
        (_macho((10, 15), command=0x24), (10, 15)),
        (_fat(_macho((11, 0)), _macho((26, 2))), (26, 2)),
        (_macho((17, 0), system=2), None),  # built for iOS
        (b"\xca\xfe\xba\xbe" + struct.pack(">I", 61) + b"\0" * 64, None),  # a Java class
        (b"#!/bin/sh\n", None),
        (b"", None),
    ):
        program.write_bytes(data)
        assert binary_minimum(program) == expected


def test_an_app_with_one_library_too_new_is_refused_by_name(tmp_path: Path) -> None:
    app = _app(tmp_path)
    assert check_app(app) == []
    (app / "Contents/new.dylib").write_bytes(_macho((MACOS_MINIMUM[0] + 1, 1)))
    assert check_app(app) == [f"Contents/new.dylib needs macOS {MACOS_MINIMUM[0] + 1}.1"]
    assert [path.name for path, _ in too_new(app)] == ["new.dylib"]


def test_an_app_that_promises_an_older_macos_is_refused(tmp_path: Path) -> None:
    assert "says it needs macOS 12, not" in check_app(_app(tmp_path, "12.0"))[0]


def test_nothing_to_read_is_a_failure_and_not_a_pass(tmp_path: Path) -> None:
    assert len(check_app(tmp_path / "Raiker.app")) == 2


def test_macos_26_is_recognised_under_the_number_older_programs_are_given() -> None:
    assert parse("16.0") == parse("26.0") == (26, 0)
    assert parse("26.2.1") == (26, 2)
    assert parse("unknown") is None


@pytest.mark.parametrize(("release", "state"), [("15.7.1", "fail"), ("16.0", "pass"), ("26.0", "pass"), ("27.3.1", "pass")])
def test_an_older_mac_is_told_what_raiker_needs(monkeypatch: pytest.MonkeyPatch, release: str, state: str) -> None:
    monkeypatch.setattr(system_check.sys, "platform", "darwin")
    monkeypatch.setattr(system_check.platform, "mac_ver", lambda: (release, ("", "", ""), "arm64"))
    found, _, remedy = system_check.os_support()
    assert found == state
    assert (named(MACOS_MINIMUM) in remedy) is (state == "fail")


@pytest.mark.parametrize(("here", "installed"), [((26, 0), False), ((27, 0), True)])
def test_an_update_that_would_not_open_here_is_not_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, here: tuple[int, int], installed: bool
) -> None:
    current = _app(tmp_path)
    (current / "old").write_text("", encoding="utf-8")
    monkeypatch.setattr(desktop_update, "_run", lambda argv: _app(Path(argv[-1]), "27.0"))
    monkeypatch.setattr(desktop_update, "running", lambda: here)

    def update() -> None:
        apply_desktop_update(install=DesktopInstall("mac_app", current), artifact=tmp_path / "a.zip",
                             version="2.0.0", signed_install=False, launch=False)

    if installed:
        update()
    else:
        with pytest.raises(UpdateError, match="desktop_update_needs_newer_macos"):
            update()
    assert (current / "old").exists() is not installed


def test_every_statement_of_the_minimum_agrees() -> None:
    major = MACOS_MINIMUM[0]
    config = yaml.safe_load((ROOT / "desktop/electron-builder.yml").read_text(encoding="utf-8"))
    assert parse(config["mac"]["minimumSystemVersion"]) == MACOS_MINIMUM
    # Built on the oldest supported version, so that version is installed and tested.
    assert DESKTOP_TARGETS_BY_ID["macos-arm64"].target.runner == f"macos-{major}"
    for name in ("README.md", "docs/guide/getting-started.md", "docs/guide/beta.md"):
        stated = re.findall(r"macOS (\d+)(?:\+| or later)", (ROOT / name).read_text(encoding="utf-8"))
        assert stated and set(stated) == {str(major)}, name


def test_the_check_runs_in_every_macos_package_build() -> None:
    source = (ROOT / "raiker/app/desktop_build.py").read_text(encoding="utf-8")
    assert "check_app(app)" in source
