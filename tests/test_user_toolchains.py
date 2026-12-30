"""An interpreter a toolchain manager installed in the home folder can run in the sandbox.

One install folder below a recognised store, read-only, and only when nothing in
it looks like a credential; the home folder itself stays out of reach.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from raiker.execution.commands import sandboxed_program, user_toolchains
from raiker.execution.commands.backends import native


def _uv_python(home: Path) -> Path:
    install = home / ".local" / "share" / "uv" / "python" / "cpython-3.12.8-linux-x86_64-gnu"
    (install / "bin").mkdir(parents=True)
    (install / "lib").mkdir()
    (install / "lib" / "os.py").write_text("# stdlib\n", encoding="utf-8")
    interpreter = install / "bin" / "python3"
    interpreter.write_text("", encoding="utf-8")
    return interpreter


def test_the_install_folder_is_the_one_below_the_store(tmp_path: Path) -> None:
    interpreter = _uv_python(tmp_path)
    prefix = user_toolchains.install_prefix(interpreter, tmp_path)
    assert prefix == interpreter.parent.parent
    assert user_toolchains.reachable_prefix(interpreter, tmp_path) == prefix


def test_anything_else_in_the_home_is_not_an_install(tmp_path: Path) -> None:
    other = tmp_path / "bin" / "python3"
    other.parent.mkdir()
    other.write_text("", encoding="utf-8")
    assert user_toolchains.install_prefix(other, tmp_path) is None
    # The store itself, with no version folder between, is not one either.
    store = tmp_path / ".pyenv" / "versions"
    store.mkdir(parents=True)
    assert user_toolchains.install_prefix(store / "python", tmp_path) is None


@pytest.mark.parametrize("secret", [".npmrc", "credentials.toml", "id_ed25519", "server.pem"])
def test_an_install_holding_a_credential_is_refused(tmp_path: Path, secret: str) -> None:
    interpreter = _uv_python(tmp_path)
    prefix = interpreter.parent.parent
    (prefix / "etc").mkdir()
    (prefix / "etc" / secret).write_text("token\n", encoding="utf-8")
    assert user_toolchains.refusal(prefix) == "user_toolchain_holds_credentials"
    assert user_toolchains.reachable_prefix(interpreter, tmp_path) is None


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privilege on Windows")
def test_an_install_linking_out_of_itself_is_refused(tmp_path: Path) -> None:
    interpreter = _uv_python(tmp_path)
    notes = tmp_path / "notes"
    notes.mkdir()
    os.symlink(notes, interpreter.parent.parent / "lib" / "notes")
    assert user_toolchains.refusal(interpreter.parent.parent) == "user_toolchain_link_leaves_install"


def test_the_sandbox_finds_a_home_toolchain_interpreter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(sandboxed_program.sys, "platform", "linux")
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setattr(sandboxed_program.shutil, "which", lambda name, path=None: str(interpreter))
    found = sandboxed_program.sandbox_interpreter("python3", str(interpreter.parent), workspace)
    assert found == interpreter.absolute()


def test_a_plain_home_interpreter_is_still_passed_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    loose = home / "bin" / "python3"
    loose.parent.mkdir(parents=True)
    loose.write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(sandboxed_program.sys, "platform", "linux")
    monkeypatch.setattr(sandboxed_program.shutil, "which", lambda name, path=None: str(loose))
    with pytest.raises(FileNotFoundError):
        sandboxed_program.sandbox_interpreter("python3", str(loose.parent), tmp_path / "ws")


def test_linux_mounts_only_the_install_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(native.sys, "platform", "linux")
    mounts = native.toolchain_mounts(interpreter, tmp_path / "ws")
    assert mounts == [str(interpreter.parent.parent)]
    # The versioned name is the same program, and needs the same folder.
    versioned = interpreter.with_name("python3.12")
    versioned.write_text("", encoding="utf-8")
    assert native.toolchain_mounts(versioned, tmp_path / "ws") == mounts
    other = interpreter.with_name("python3.12-config")
    other.write_text("", encoding="utf-8")
    assert native.toolchain_mounts(other, tmp_path / "ws") == []


def test_windows_and_macos_run_a_cached_copy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(user_toolchains, "needs_copy", lambda: True)
    base = tmp_path / "sandbox-base"
    first = sandboxed_program._reachable_interpreter(interpreter, base)
    assert base / "toolchains" in first.parents
    assert first.name == "python3" and (first.parent.parent / "lib" / "os.py").is_file()
    # Reused, not copied again.
    assert sandboxed_program._reachable_interpreter(interpreter, base) == first


def _ship(prefix: Path, relative: str, text: str = "x\n") -> Path:
    path = prefix / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "relative",
    [
        "lib/python3.12/secrets.py",
        "lib/python3.13t/secrets.py",
        "Lib/secrets.py",
        "lib/python3.12/__pycache__/secrets.cpython-312.pyc",
        "lib/python3.12/__pycache__/secrets.cpython-312.opt-1.pyc",
        "lib/python3.12/site-packages/pip/_vendor/certifi/cacert.pem",
        "lib/python3.12/test/certdata/keycert.pem",
    ],
)
def test_files_every_python_ships_do_not_refuse_it(tmp_path: Path, relative: str) -> None:
    interpreter = _uv_python(tmp_path)
    prefix = interpreter.parent.parent
    if relative.startswith("Lib/"):
        (prefix / "lib" / "os.py").unlink()
        (prefix / "lib").rmdir()  # one folder with `Lib` where case is ignored
    _ship(prefix, relative)
    assert user_toolchains.reachable_prefix(interpreter, tmp_path) == prefix


@pytest.mark.parametrize(
    "relative",
    [
        "secrets.py",
        "etc/secrets.py",
        "lib/python3.12/secrets.json",
        "lib/python3.12/site-packages/secrets.py",
        "lib/python3.12/site-packages/mine/cacert.pem",
        "lib/python3.12/site-packages/test/server.key",
        "lib/python3.12/test/credentials.json",
        "cacert.pem",
    ],
)
def test_the_same_names_elsewhere_are_still_refused(tmp_path: Path, relative: str) -> None:
    interpreter = _uv_python(tmp_path)
    _ship(interpreter.parent.parent, relative)
    assert user_toolchains.refusal(interpreter.parent.parent) == "user_toolchain_holds_credentials"


def test_a_private_key_in_pips_certificate_list_is_refused(tmp_path: Path) -> None:
    interpreter = _uv_python(tmp_path)
    prefix = interpreter.parent.parent
    _ship(
        prefix,
        "lib/python3.12/site-packages/pip/_vendor/certifi/cacert.pem",
        "-----BEGIN " + "PRIVATE KEY-----\n",
    )
    assert user_toolchains.refusal(prefix) == "user_toolchain_holds_credentials"


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privilege on Windows")
def test_the_stores_link_to_an_exact_version_is_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    interpreter.chmod(0o755)
    store = interpreter.parent.parent.parent
    link = store / "cpython-3.12-linux-x86_64-gnu"
    os.symlink(interpreter.parent.parent, link)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    found = sandboxed_program.sandbox_interpreter("python3", str(link / "bin"), tmp_path / "ws")
    # By the install's own name, so the mount or copy is of the real folder.
    assert found == interpreter


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privilege on Windows")
def test_a_store_link_to_anywhere_else_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    store = _uv_python(home).parent.parent.parent
    other = home / "notes"
    (other / "bin").mkdir(parents=True)
    (other / "bin" / "python3").write_text("", encoding="utf-8")
    (other / "bin" / "python3").chmod(0o755)
    os.symlink(other, store / "cpython-9.9")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    path = str(store / "cpython-9.9" / "bin")
    with pytest.raises(FileNotFoundError):
        sandboxed_program.sandbox_interpreter("python3", path, tmp_path / "ws")


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privilege on Windows")
def test_a_virtualenv_falls_back_to_its_reachable_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    interpreter.chmod(0o755)
    venv = home / "project" / ".venv"
    (venv / "bin").mkdir(parents=True)
    os.symlink(interpreter, venv / "bin" / "python3")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    path, workspace = str(venv / "bin"), tmp_path / "ws"
    # A bare link is not a virtualenv, and the virtualenv itself stays out.
    with pytest.raises(FileNotFoundError):
        sandboxed_program._environment_base("python3", path, workspace)
    (venv / "pyvenv.cfg").write_text("", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        sandboxed_program.sandbox_interpreter("python3", path, workspace)
    assert sandboxed_program._environment_base("python3", path, workspace) == interpreter.resolve()
    # Its base must pass the same check as any other install.
    _ship(interpreter.parent.parent, "etc/credentials.toml")
    with pytest.raises(FileNotFoundError):
        sandboxed_program._environment_base("python3", path, workspace)


@pytest.mark.skipif(sys.platform == "win32", reason="symlinks need privilege on Windows")
def test_raikers_own_python_is_looked_for_last(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opened from the Dock, Raiker sees neither its environment nor any `python`."""
    home = tmp_path / "home"
    interpreter = _uv_python(home)
    interpreter.chmod(0o755)
    venv = home / "project" / ".venv"
    (venv / "bin").mkdir(parents=True)
    (venv / "pyvenv.cfg").write_text("", encoding="utf-8")
    os.symlink(interpreter, venv / "bin" / "python")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setattr(sys, "executable", str(venv / "bin" / "python"))
    system = tmp_path / "system"
    system.mkdir()
    workspace = tmp_path / "ws"
    assert sandboxed_program.find_interpreter("python", str(system), workspace) == interpreter.resolve()
    with pytest.raises(FileNotFoundError):
        sandboxed_program.find_interpreter("node", str(system), workspace)

    # A packaged Raiker is not an interpreter: the computer's python3 is used.
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(FileNotFoundError):
        sandboxed_program.find_interpreter("python", str(system), workspace)
    (system / "python3").write_text("", encoding="utf-8")
    (system / "python3").chmod(0o755)
    assert sandboxed_program.find_interpreter("python", str(system), workspace) == system / "python3"

    # One already on PATH is still the first choice.
    monkeypatch.setattr(sys, "frozen", False, raising=False)
    (system / "python").write_text("", encoding="utf-8")
    (system / "python").chmod(0o755)
    assert sandboxed_program.find_interpreter("python", str(system), workspace) == system / "python"
