# SPDX-License-Identifier: Apache-2.0
"""Which install folders the macOS sandbox opens, read-only, for an interpreter."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from raiker.execution.commands.backends import native

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX install paths")


@pytest.fixture(autouse=True)
def _mac(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(native.sys, "platform", "darwin")


def _python(prefix: Path) -> Path:
    (prefix / "bin").mkdir(parents=True)
    interpreter = prefix / "bin" / "python3"
    interpreter.write_text("")
    return interpreter


def test_homebrew_opens_programs_and_never_its_data_or_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    brew = tmp_path.resolve() / "homebrew"
    interpreter = _python(brew)
    for part in ("Cellar", "var", "etc"):
        (brew / part).mkdir()
    monkeypatch.setattr(native, "_HOMEBREW", (brew,))
    mounts = set(native.toolchain_mounts(interpreter, tmp_path / "copy"))
    assert mounts == {str(brew / "bin"), str(brew / "Cellar")}


def test_a_system_install_opens_only_its_own_prefix(tmp_path: Path) -> None:
    prefix = tmp_path.resolve() / "Versions" / "3.12"
    assert native.toolchain_mounts(_python(prefix), tmp_path / "copy") == [str(prefix)]


@pytest.mark.parametrize("prefix", ["/Users/someone/python", "/Users/someone", "/Users"])
def test_no_users_home_is_opened(prefix: str) -> None:
    assert native.toolchain_mounts(f"{prefix}/bin/python3", Path("/copies/task")) == []


def test_a_program_that_is_not_an_interpreter_opens_nothing(tmp_path: Path) -> None:
    assert native.toolchain_mounts(tmp_path / "bin" / "psql", tmp_path / "copy") == []


def test_every_mac_run_reaches_homebrew_programs_and_only_its_public_tls_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    brew = tmp_path.resolve() / "homebrew"
    for part in ("bin", "var", "etc/openssl@4/private", "etc/openssl@4/certs"):
        (brew / part).mkdir(parents=True)
    (brew / "etc/openssl@4/openssl.cnf").write_text("")
    monkeypatch.setattr(native, "_HOMEBREW", (brew,))
    assert set(native.shared_program_mounts()) == {
        str(brew / "bin"), str(brew / "etc/openssl@4/openssl.cnf"), str(brew / "etc/openssl@4/certs"),
    }


def test_the_path_keeps_only_folders_the_sandbox_can_open(tmp_path: Path) -> None:
    copy = tmp_path.resolve() / "copy"
    (copy / "bin").mkdir(parents=True)
    search = f"/Users/someone/.local/bin:/opt/tools/bin:/usr/bin:/secret/bin:/bin:{copy}/bin:relative"
    assert native.reachable_path(search, ["/opt/tools"], copy) == f"/opt/tools/bin:/usr/bin:/bin:{copy}/bin"
