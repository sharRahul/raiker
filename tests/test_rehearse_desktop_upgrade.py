"""The upgrade rehearsal installs only a package whose checksum it verified."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from scripts.rehearse_desktop_upgrade import installer


def _package(directory: Path, name: str, body: bytes) -> str:
    (directory / name).write_bytes(body)
    return hashlib.sha256(body).hexdigest()


def test_a_listed_package_is_returned_with_its_digest(tmp_path: Path) -> None:
    digest = _package(tmp_path, "Raiker-1.0.0-linux-x86_64.deb", b"deb")
    (tmp_path / "SHA256SUMS.txt").write_text(f"{digest}  Raiker-1.0.0-linux-x86_64.deb\n", encoding="utf-8")
    path, found = installer(tmp_path, "*.deb", "SHA256SUMS.txt")
    assert path.name == "Raiker-1.0.0-linux-x86_64.deb" and found == digest


def test_a_wrong_checksum_is_refused(tmp_path: Path) -> None:
    _package(tmp_path, "Raiker-1.0.0-linux-x86_64.deb", b"deb")
    (tmp_path / "SHA256SUMS.txt").write_text(f"{'0' * 64}  Raiker-1.0.0-linux-x86_64.deb\n", encoding="utf-8")
    with pytest.raises(ValueError, match="checksum"):
        installer(tmp_path, "*.deb", "SHA256SUMS.txt")


def test_two_matching_packages_are_refused(tmp_path: Path) -> None:
    _package(tmp_path, "a.deb", b"a")
    _package(tmp_path, "b.deb", b"b")
    (tmp_path / "SHA256SUMS.txt").write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="Expected one"):
        installer(tmp_path, "*.deb", "SHA256SUMS.txt")
