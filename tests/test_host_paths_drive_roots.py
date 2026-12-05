"""The picker's top level lists drives without touching them."""
from __future__ import annotations

import ctypes
import types

import pytest

from raiker.api import routes_host


def test_drive_letters_come_from_the_kernel_mask_and_name_slow_kinds(monkeypatch: pytest.MonkeyPatch) -> None:
    kinds = {"C": 3, "G": 2, "Z": 4}
    kernel32 = types.SimpleNamespace(
        # C (bit 2), G (bit 6), Z (bit 25)
        GetLogicalDrives=lambda: (1 << 2) | (1 << 6) | (1 << 25),
        GetDriveTypeW=lambda root: kinds[root[0]],
    )
    monkeypatch.setattr(routes_host.os, "name", "nt")
    monkeypatch.setattr(ctypes, "windll", types.SimpleNamespace(kernel32=kernel32), raising=False)

    def never_probe(self: object) -> bool:
        raise AssertionError("a drive root was probed")

    monkeypatch.setattr(routes_host.Path, "is_dir", never_probe)

    roots = routes_host._drive_roots()

    assert [root["name"] for root in roots] == ["C:", "G: (removable)", "Z: (network)"]
    assert [root["path"] for root in roots] == ["C:\\", "G:\\", "Z:\\"]
