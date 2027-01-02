# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from raiker.app.desktop_build import pyinstaller_command, restore_native_runner, runner_problems
from scripts.build_installer import _WXS


def test_windows_desktop_command_bundles_runtime_web_and_tray(tmp_path: Path) -> None:
    command = pyinstaller_command(
        source_root=tmp_path / "source",
        web_assets=tmp_path / "web",
        out_dir=tmp_path / "out",
        platform_name="win32",
    )

    joined = " ".join(command)
    assert "PyInstaller" in joined
    assert "--onedir" in command
    assert "--windowed" in command
    assert command[command.index("--icon") + 1] == str(tmp_path / "source/raiker/assets/raiker-icon.ico")
    assert "launcher.py" in joined
    assert str(tmp_path / "web") in joined
    assert "pystray" in joined
    assert "PIL" in joined
    # The frozen host must carry Raiker's own data files and lazily-resolved
    # modules, or it stops on its first read of `raiker/config`.
    assert command[command.index("--collect-data") + 1] == "raiker"
    assert command[command.index("--collect-submodules") + 1] == "raiker"


def test_windows_installer_adds_a_start_menu_shortcut_to_the_frozen_runtime() -> None:
    assert 'Id="ApplicationProgramsFolder"' in _WXS
    assert 'Name="Raiker"' in _WXS
    assert 'Target="[INSTALLFOLDER]desktop\\Raiker\\Raiker.exe"' in _WXS
    assert '<ComponentGroupRef Id="Payload" />' in _WXS


def test_voice_freeze_refuses_unavailable_pinned_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import pytest

    from raiker.app import desktop_build

    (tmp_path / "raiker/app").mkdir(parents=True)
    (tmp_path / "raiker/app/launcher.py").write_text("")
    (tmp_path / "web").mkdir()
    (tmp_path / "web/index.html").write_text("")
    (tmp_path / "requirements").mkdir()
    (tmp_path / "requirements/voice.txt").write_text("test-runtime==1.0 \\\n    --hash=sha256:abc\n")

    def missing(_name: str) -> str:
        raise desktop_build.metadata.PackageNotFoundError

    monkeypatch.setattr(desktop_build.metadata, "version", missing)
    with pytest.raises(SystemExit, match="voice runtime missing"):
        desktop_build.freeze_host(source_root=tmp_path, web_assets=tmp_path / "web",
                                  out_dir=tmp_path / "out", bundle_voice=True)
    monkeypatch.setattr(desktop_build.metadata, "version", lambda _name: "2.0")
    with pytest.raises(SystemExit, match="voice runtime mismatch"):
        desktop_build.freeze_host(source_root=tmp_path, web_assets=tmp_path / "web",
                                  out_dir=tmp_path / "out", bundle_voice=True)
    assert not (tmp_path / "out").exists()


def test_ordinary_build_excludes_ambient_optional_voice_runtime() -> None:
    source = Path(__file__).resolve().parents[1]
    ordinary = pyinstaller_command(source_root=source, web_assets=source / "web/dist", out_dir=source / "desktop-dist")
    private = pyinstaller_command(source_root=source, web_assets=source / "web/dist", out_dir=source / "desktop-dist",
                                 bundle_voice=True)
    for module in ("kokoro_onnx", "onnxruntime", "phonemizer", "espeakng_loader"):
        assert any(ordinary[i:i + 2] == ["--exclude-module", module] for i in range(len(ordinary) - 1))
        assert any(private[i:i + 2] == ["--collect-all", module] for i in range(len(private) - 1))


def test_a_packaged_command_runner_that_was_changed_refuses_the_build(tmp_path: Path) -> None:
    native = tmp_path / "mac-arm64/Raiker.app/Contents/Resources/host/_internal/raiker/native/macos-arm64"
    native.mkdir(parents=True)
    runner = native / "raiker-command-runner"
    runner.write_bytes(b"built")
    (native / "digest.json").write_text(
        json.dumps({"platform": "macos-arm64", "binary": runner.name, "sha256": hashlib.sha256(b"built").hexdigest()}), encoding="utf-8"
    )
    assert runner_problems(tmp_path, "macos-arm64") == []
    runner.write_bytes(b"built, then signed again")
    assert "changed after its fingerprint" in runner_problems(tmp_path, "macos-arm64")[0]
    runner.unlink()
    assert "missing" in runner_problems(tmp_path, "macos-arm64")[0]


def test_packaging_leaves_the_command_runner_as_it_was_built() -> None:
    config = (Path(__file__).parents[1] / "desktop/electron-builder.yml").read_text(encoding="utf-8")
    assert 'signIgnore: ["/raiker-command-runner$"]' in config


def test_the_frozen_host_carries_the_runner_exactly_as_built(tmp_path: Path) -> None:
    built = tmp_path / "source/raiker/native/macos-arm64"
    frozen = tmp_path / "host/_internal/raiker/native/macos-arm64"
    for folder, contents in ((built, b"built"), (frozen, b"signed by the freezer")):
        folder.mkdir(parents=True)
        (folder / "raiker-command-runner").write_bytes(contents)
        (folder / "digest.json").write_text(
            json.dumps({"platform": "macos-arm64", "binary": "raiker-command-runner", "sha256": hashlib.sha256(b"built").hexdigest()}),
            encoding="utf-8",
        )
    assert runner_problems(tmp_path, "macos-arm64")
    restore_native_runner(source_root=tmp_path / "source", host_dir=tmp_path / "host")
    assert runner_problems(tmp_path, "macos-arm64") == []


@pytest.mark.parametrize(("target", "tags"), [
    ("windows-x86_64", ("windows-amd64", "wsl-x86_64")),
    ("linux-x86_64", ("linux-x86_64",)),
    ("linux-arm64", ("linux-aarch64",)),
    ("macos-arm64", ("macos-arm64",)),
])
def test_each_host_requires_all_its_runner_manifests(
    tmp_path: Path, target: str, tags: tuple[str, ...],
) -> None:
    assert runner_problems(tmp_path, target)
    host = tmp_path / "resources/host/_internal"
    host.mkdir(parents=True)
    assert len(runner_problems(tmp_path, target)) == len(tags)
    for tag in tags:
        folder = host / "raiker/native" / tag
        folder.mkdir(parents=True)
        name = "raiker-command-runner.exe" if tag == "windows-amd64" else "raiker-command-runner"
        (folder / name).write_bytes(b"runner")
        manifest = folder / "digest.json"
        assert any(str(manifest) in problem for problem in runner_problems(tmp_path, target))
        manifest.write_text("{", encoding="utf-8")
        assert any("invalid" in problem for problem in runner_problems(tmp_path, target))
        manifest.write_text(json.dumps({
            "binary": name, "platform": tag, "sha256": hashlib.sha256(b"runner").hexdigest(),
        }), encoding="utf-8")
    assert runner_problems(tmp_path, target) == []
    (tmp_path / "second/host/_internal").mkdir(parents=True)
    assert len(runner_problems(tmp_path, target)) == len(tags)
