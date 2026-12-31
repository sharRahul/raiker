"""The source setup installs pinned tools and locked packages, and says what it did.

No test here downloads anything: the starter script's pin reader is run against
the real lock, and fetching is driven through archives built on the spot.
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "scripts/toolchain-lock.json").read_text(encoding="utf-8"))
TARGETS = {"darwin-arm64", "darwin-x64", "linux-arm64", "linux-x64", "win32-arm64", "win32-x64"}


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("setup_raiker", ROOT / "scripts/setup_raiker.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["setup_raiker"] = module
    spec.loader.exec_module(module)
    return module


setup = _load()


def _stamps(folder: Path) -> Any:
    return setup.Stamps(folder / "state/state.json")


def test_every_tool_is_pinned_by_version_and_checksum_for_every_platform() -> None:
    for tool in ("uv", "node"):
        entry = LOCK[tool]
        assert set(entry["artifacts"]) == TARGETS
        for artifact in entry["artifacts"].values():
            assert artifact["url"].startswith("https://")
            assert entry["version"] in artifact["url"]
            assert re.fullmatch(r"[0-9a-f]{64}", artifact["sha256"])
        digests = [artifact["sha256"] for artifact in entry["artifacts"].values()]
        assert len(set(digests)) == len(digests)


def test_setup_and_ci_resolve_the_lock_with_the_same_uv() -> None:
    """Two uv versions can write the same resolution differently, and CI compares."""
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert f'"uv=={LOCK["uv"]["version"]}"' in workflow


def test_pinned_versions_meet_what_the_packages_declare() -> None:
    assert tuple(map(int, LOCK["python"].split("."))) >= setup.MINIMUM_PYTHON
    for name in ("web", "desktop"):
        engines = json.loads((ROOT / name / "package.json").read_text(encoding="utf-8"))["engines"]
        assert int(LOCK["node"]["version"].split(".")[0]) >= int(engines["node"].removeprefix(">="))


def test_new_releases_wait_before_they_can_be_locked() -> None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["tool"]["uv"]["exclude-newer"] == "3 days"
    for name in ("web", "desktop"):
        assert "min-release-age=3" in (ROOT / name / ".npmrc").read_text(encoding="utf-8").splitlines()


def test_ci_installs_the_locked_versions_by_hash() -> None:
    action = yaml.safe_load((ROOT / ".github/actions/setup-python/action.yml").read_text(encoding="utf-8"))
    commands = "\n".join(step.get("run", "") for step in action["runs"]["steps"])
    assert "--require-hashes --no-deps -r requirements/release-build.txt" in commands
    assert "[dev]" not in commands


@pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")
def test_the_shell_starter_reads_the_same_pins_as_the_json() -> None:
    script = "source ./setup-raiker.sh; uv_version; python_version; " + "; ".join(
        f"pin {target} url; pin {target} sha256" for target in sorted(TARGETS)
    )
    printed = subprocess.run(
        ["bash", "-c", script], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    expected = [LOCK["uv"]["version"], LOCK["python"]]
    for target in sorted(TARGETS):
        artifact = LOCK["uv"]["artifacts"][target]
        expected += [artifact["url"], artifact["sha256"]]
    assert printed == expected


@pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")
def test_the_shell_starter_installs_nothing_when_the_checksum_is_wrong(tmp_path: Path) -> None:
    checkout, stubs = tmp_path / "raiker", tmp_path / "bin"
    (checkout / "scripts").mkdir(parents=True)
    stubs.mkdir()
    shutil.copy(ROOT / "setup-raiker.sh", checkout)
    shutil.copy(ROOT / "scripts/toolchain-lock.json", checkout / "scripts")
    curl = stubs / "curl"
    curl.write_text(
        '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = -o ] && echo tampered > "$2"; shift; done\n',
        encoding="utf-8",
    )
    curl.chmod(0o755)
    answer = subprocess.run(
        ["bash", str(checkout / "setup-raiker.sh")], capture_output=True, text=True, check=False,
        env={**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}", "RAIKER_SETUP_ALLOW_ROOT": "1"},
    )
    assert answer.returncode == 1
    assert "does not match its pinned checksum" in answer.stderr
    assert list((checkout / ".tools").iterdir()) == []


@pytest.mark.parametrize(
    ("system", "machine", "target"),
    [("Darwin", "arm64", "darwin-arm64"), ("Linux", "x86_64", "linux-x64"),
     ("Linux", "aarch64", "linux-arm64"), ("Windows", "AMD64", "win32-x64")],
)
def test_platform_names_map_to_pins(system: str, machine: str, target: str) -> None:
    assert setup.current_target(system, machine) == target


def test_an_unpinned_platform_is_refused_by_name() -> None:
    with pytest.raises(setup.SetupError, match="FreeBSD"):
        setup.current_target("FreeBSD", "amd64")


class _Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def _progress(folder: Path, stream: io.StringIO | None = None, **options: bool) -> Any:
    return setup.Progress(2, folder / "setup.log", stream=stream or io.StringIO(), **options)


def _python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


def _screen(written: str) -> list[str]:
    """What stays on a terminal: a carriage return overwrites from the left."""
    rows = []
    for row in written.split("\n"):
        shown = ""
        for part in row.split("\r"):
            shown = part + shown[len(part):]
        rows.append(shown.rstrip())
    return rows


def test_a_terminal_shows_one_live_line_and_keeps_only_the_result(tmp_path: Path) -> None:
    terminal = _Terminal()
    progress = _progress(tmp_path, terminal)
    with progress.step("Web build"):
        assert progress.run(_python("import time; print('compiling', flush=True); time.sleep(.5); print('last')")) == 0
    with progress.step("Desktop build"):
        progress.note("up to date")
    written = terminal.getvalue()
    assert re.search(r"\[1/2\] Web build \(0s\)  compiling", written)
    assert _screen(written) == ["✓ [1/2] Web build (0s)", "✓ [2/2] Desktop build (up to date)", ""]
    log = (tmp_path / "setup.log").read_text(encoding="utf-8")
    assert "==> [1/2] Web build" in log and "compiling\nlast\n" in log


def test_away_from_a_terminal_steps_are_plain_lines(tmp_path: Path) -> None:
    stream = io.StringIO()
    progress = _progress(tmp_path, stream)
    with progress.step("Web build"):
        progress.run(_python("print('noise')"))
    assert stream.getvalue() == "→ [1/2] Web build\n✓ [1/2] Web build (0s)\n"


def test_a_failed_command_shows_the_end_of_its_output_and_the_log(tmp_path: Path) -> None:
    terminal = _Terminal()
    progress = _progress(tmp_path, terminal)
    code = "import sys; [print('line', n, flush=True) for n in range(100)]; print('the cause', file=sys.stderr); sys.exit(3)"
    with pytest.raises(setup.SetupError, match="setup.log"), progress.step("Web build"):
        setup.run(progress, _python(code), env=dict(os.environ), failure="The web build failed.")
    screen = _screen(terminal.getvalue())
    assert "    the cause" in screen
    assert "    line 10" not in screen
    assert screen[-2] == "✗ [1/2] Web build (0s)"
    assert "line 10\n" in (tmp_path / "setup.log").read_text(encoding="utf-8")


def test_verbose_prints_every_line_once(tmp_path: Path) -> None:
    terminal = _Terminal()
    progress = _progress(tmp_path, terminal, verbose=True)
    with progress.step("Web build"):
        progress.run(_python("print('one'); print('two'); raise SystemExit(1)"))
    assert "\r" not in terminal.getvalue()
    assert terminal.getvalue().count("one") == 1


def test_the_live_line_never_wraps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup.shutil, "get_terminal_size", lambda: os.terminal_size((40, 24)))
    terminal = _Terminal()
    progress = _progress(tmp_path, terminal)
    with progress.step("Web build"):
        progress.run(_python("import sys, time; sys.stdout.reconfigure(encoding='utf-8'); print('\\x1b[31m' + '界x' * 200, flush=True); time.sleep(.4)"))
    drawn = re.split(r"[\r\n]", terminal.getvalue())
    assert max(map(len, drawn)) <= 39
    assert not any("\x1b" in part or "界" in part for part in drawn)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_the_log_is_the_owners_and_starts_afresh(tmp_path: Path) -> None:
    log = tmp_path / "setup.log"
    log.write_text("an older run", encoding="utf-8")
    log.chmod(0o644)
    _progress(tmp_path)
    assert log.read_text(encoding="utf-8") == ""
    assert log.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("failures", [1, 3])
def test_a_download_is_tried_three_times_and_reported_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failures: int
) -> None:
    codes = [7] * failures + [0]
    commands: list[list[str]] = []

    def run(command: list[str], *, report: bool, **_options: object) -> int:
        commands.append(command)
        assert report is (len(commands) == 3)
        return codes[len(commands) - 1]

    progress = _progress(tmp_path)
    monkeypatch.setattr(progress, "run", run)
    monkeypatch.setattr(setup.shutil, "which", lambda name: name)
    monkeypatch.setattr(setup.time, "sleep", lambda _seconds: None)
    if failures == 3:
        with pytest.raises(setup.SetupError, match="Could not download"):
            setup.download("https://example.invalid/a", tmp_path / "a", progress)
    else:
        setup.download("https://example.invalid/a", tmp_path / "a", progress)
    assert len(commands) == min(failures + 1, 3)
    # macOS's curl exits 0 after a failed connection when it is given --retry.
    assert not any("--retry" in command for command in commands)
    assert "curl -fsSL --retry" not in (ROOT / "setup-raiker.sh").read_text(encoding="utf-8")


def test_a_step_that_needs_the_reader_is_not_ticked(tmp_path: Path) -> None:
    stream = io.StringIO()
    progress = _progress(tmp_path, stream)
    with progress.step("Sandbox runner"):
        progress.note("skipped, needs Rust", attention=True)
    with progress.step("Check"):
        pass
    assert "! [1/2] Sandbox runner (skipped, needs Rust)" in stream.getvalue()
    assert "✓ [2/2] Check (0s)" in stream.getvalue()


def test_the_window_gets_every_step_as_events(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    progress = setup.EventProgress(["Web build", "Sandbox runner", "Check"], tmp_path / "setup.log")
    with progress.step("Web build"):
        progress.run(_python("import time; print('compiling', flush=True); time.sleep(.4)"))
    with progress.step("Sandbox runner"):
        progress.note("skipped, needs Rust", attention=True)
    with pytest.raises(setup.SetupError) as failure, progress.step("Check"):
        setup.run(progress, _python("print('the cause'); raise SystemExit(2)"), env=dict(os.environ), failure="No.")
    progress.failed(str(failure.value))
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [stage["title"] for stage in events[0]["stages"]] == ["Web build", "Sandbox runner", "Check"]
    assert {"type": "activity", "id": "install-1", "line": "compiling"} in events
    states = [(event["id"], event["state"], event["detail"]) for event in events if event["type"] == "stage"]
    assert states == [
        ("install-1", "running", ""), ("install-1", "done", ""),
        ("install-2", "running", ""), ("install-2", "skipped", "Skipped, needs Rust"),
        ("install-3", "running", ""), ("install-3", "failed", ""),
    ]
    assert events[-1]["type"] == "failed" and events[-1]["detail"] == "the cause"


@pytest.mark.parametrize(
    ("environ", "terminal", "system", "expected"),
    [
        ({}, True, "darwin", True),
        ({}, False, "darwin", False),
        ({"CI": "true"}, True, "darwin", False),
        ({"SSH_CONNECTION": "a b"}, True, "darwin", False),
        ({}, True, "linux", False),
        ({"WAYLAND_DISPLAY": "wayland-0"}, True, "linux", True),
    ],
)
def test_the_window_opens_only_for_someone_at_this_computer(
    environ: dict[str, str], terminal: bool, system: str, expected: bool
) -> None:
    assert setup.window_can_open(environ, terminal=terminal, system=system) is expected


@pytest.mark.skipif(os.name == "nt", reason="uses a shell script as the window")
@pytest.mark.parametrize(("body", "expected"), [('touch "$5"; sleep 5', True), ("exit 1", False), ("exec sleep 60", False)])
def test_a_window_that_does_not_open_leaves_setup_in_the_terminal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, expected: bool
) -> None:
    window = tmp_path / "electron"
    window.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    window.chmod(0o755)
    monkeypatch.setattr(setup, "electron_program", lambda _root: window)
    monkeypatch.setattr(setup, "WINDOW_SECONDS", 1)
    assert setup.open_window(tmp_path, tmp_path, ["python"], dict(os.environ)) is expected


def _rust_archives(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A pinned Rust in miniature: three archives, laid out as the real ones are."""
    lock: dict[str, Any] = {}
    for name, part, file in (("rustc", "rustc", "bin/rustc"), ("cargo", "cargo", "bin/cargo"),
                             ("rust-std", "rust-std-x86_64", "lib/rustlib/x86_64/lib/libstd.rlib")):
        path = tmp_path / f"{name}.tar.xz"
        with tarfile.open(path, "w:xz") as bundle:
            for inner in ("components", f"{part}/manifest.in", f"{part}/{file}"):
                entry = tarfile.TarInfo(f"{name}-1/{inner}")
                entry.size, entry.mode = 1, 0o755
                bundle.addfile(entry, io.BytesIO(b"x"))
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        lock[name] = {"version": "1", "artifacts": {"linux-x64": {"url": path.as_uri(), "sha256": sha}}}
    monkeypatch.setattr(
        setup, "download", lambda url, destination, _progress: shutil.copy(tmp_path / url.rsplit("/", 1)[-1], destination))
    return lock


def test_rust_is_one_folder_made_of_its_three_parts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = _rust_archives(tmp_path, monkeypatch)
    rust = setup.stage_rust(lock, "linux-x64", tmp_path / ".tools", _stamps(tmp_path), _progress(tmp_path))
    assert (rust / "bin/rustc").is_file() and (rust / "bin/cargo").is_file()
    assert (rust / "lib/rustlib/x86_64/lib/libstd.rlib").is_file()
    assert [path.name for path in (tmp_path / ".tools").iterdir()] == ["rust-1-linux-x64"]


def test_rust_with_one_wrong_part_is_not_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lock = _rust_archives(tmp_path, monkeypatch)
    lock["cargo"]["artifacts"]["linux-x64"]["sha256"] = "0" * 64
    with pytest.raises(setup.SetupError, match="cargo download does not match"):
        setup.stage_rust(lock, "linux-x64", tmp_path / ".tools", _stamps(tmp_path), _progress(tmp_path))
    assert list((tmp_path / ".tools").iterdir()) == []


def test_the_three_parts_of_rust_are_pinned_at_one_version() -> None:
    assert len({LOCK[name]["version"] for name in ("rustc", "cargo", "rust-std")}) == 1


def test_only_the_pinned_rust_is_used(tmp_path: Path) -> None:
    env = setup.rust_environment(
        tmp_path / "rust", tmp_path, {"PATH": "/usr/bin", "RUSTFLAGS": "-x", "CARGO_TARGET_DIR": "/t", "HOME": "/h"})
    assert env == {"PATH": f"{tmp_path / 'rust/bin'}{os.pathsep}/usr/bin", "HOME": "/h",
                   "CARGO_HOME": str(tmp_path / "cargo-home")}


@pytest.mark.parametrize(
    ("target", "manager", "command"),
    [
        ("darwin-arm64", "", "xcode-select --install"),
        ("win32-x64", "", "winget install Microsoft.VisualStudio.BuildTools"),
        ("win32-arm64", "", "VC.Tools.ARM64"),
        ("linux-x64", "apt-get", "sudo apt-get install build-essential"),
        ("linux-x64", "dnf", "sudo dnf install gcc"),
        ("linux-x64", "", "package manager"),
    ],
)
def test_a_missing_compiler_names_the_command_for_this_computer(target: str, manager: str, command: str) -> None:
    assert command in setup.compiler_remedy(target, lambda name: name if name == manager else None)


@pytest.mark.skipif(os.name == "nt", reason="stands in for a Unix compiler")
def test_a_compiler_that_cannot_build_is_no_compiler(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(setup.sys, "platform", "linux")
    assert not setup.compiler_works({"PATH": str(tmp_path)})
    stub = tmp_path / "cc"
    stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    stub.chmod(0o755)
    assert not setup.compiler_works({"PATH": str(tmp_path)})


def _runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, compiler: bool, build: int = 0) -> tuple[Any, Any, list[str]]:
    """The sandbox runner step in a checkout that has no runner."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts/build_native_runner.py").write_text(
        f"import sys; sys.exit(1 if '--check' in sys.argv else {build})", encoding="utf-8")
    fetched: list[str] = []
    monkeypatch.setattr(setup, "compiler_works", lambda _env: compiler)

    def stage(*_args: object) -> Path:
        fetched.append("rust")
        return tmp_path / "rust"

    monkeypatch.setattr(setup, "stage_rust", stage)
    stamps = setup.Stamps(tmp_path / "state.json")
    pending = setup.runner_step(
        _progress(tmp_path), tmp_path, Path(sys.executable), LOCK, stamps, dict(os.environ))
    return pending, stamps, fetched


def test_without_a_compiler_rust_is_not_downloaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pending, stamps, fetched = _runner(tmp_path, monkeypatch, compiler=False)
    assert "needs a C compiler" in pending and pending.endswith("Then run setup again.")
    assert fetched == [] and "runner" not in stamps.values


def test_a_runner_that_does_not_build_leaves_setup_going(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pending, stamps, _fetched = _runner(tmp_path, monkeypatch, compiler=True, build=3)
    assert "setup.log" in pending and "runner" not in stamps.values


def test_a_built_runner_is_rebuilt_when_its_source_changes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pending, stamps, fetched = _runner(tmp_path, monkeypatch, compiler=True)
    assert pending is None and fetched == ["rust"]
    python = Path(sys.executable)
    (tmp_path / "scripts/build_native_runner.py").write_text("", encoding="utf-8")  # present and intact
    env = dict(os.environ)
    assert setup.runner_current(tmp_path, python, stamps, stamps.values["runner"], env)
    assert not setup.runner_current(tmp_path, python, stamps, "changed", env)
    # One that setup did not build is the owner's, and stays.
    assert setup.runner_current(tmp_path, python, setup.Stamps(tmp_path / "none.json"), "any", env)


def test_waiting_passes_on_what_went_wrong(tmp_path: Path) -> None:
    def broken() -> None:
        raise setup.SetupError("no room")

    with pytest.raises(setup.SetupError, match="no room"):
        _progress(tmp_path).wait("unpacking", broken)


def test_ci_keeps_the_full_output() -> None:
    assert setup.wants_every_line({"CI": "true"})
    assert not setup.wants_every_line({"CI": "false"})
    assert not setup.wants_every_line({})


@pytest.mark.parametrize(("seconds", "shown"), [(0.4, "0s"), (59.9, "59s"), (125, "2m 05s")])
def test_elapsed_time_reads_plainly(seconds: float, shown: str) -> None:
    assert setup.elapsed(seconds) == shown


def _archive(folder: Path, name: str) -> Path:
    source = folder / "source" / "tool-1.0"
    (source / "bin").mkdir(parents=True)
    (source / "bin/tool").write_text("tool", encoding="utf-8")
    archive = folder / name
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive, "w") as bundle:
            bundle.write(source / "bin/tool", "tool-1.0/bin/tool")
    else:
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(source, "tool-1.0")
    return archive


@pytest.mark.parametrize("name", ["tool.tar.gz", "tool.zip"])
def test_a_tool_is_unpacked_once_and_then_reused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    archive = _archive(tmp_path, name)
    fetched: list[str] = []

    def download(url: str, destination: Path, _progress: object) -> None:
        fetched.append(url)
        shutil.copy(archive, destination)

    monkeypatch.setattr(setup, "download", download)
    pin = setup.Artifact("1.0", f"https://example.invalid/{name}", setup.digest_of(archive))
    tools = tmp_path / ".tools"
    for _ in range(2):
        entry = setup.stage_tool("tool", pin, "linux-x64", tools, _stamps(tmp_path), _progress(tmp_path))
        assert (entry / "bin/tool").read_text(encoding="utf-8") == "tool"
    assert len(fetched) == 1
    assert [path.name for path in tools.iterdir()] == ["tool-1.0-linux-x64"]


def test_a_tool_whose_checksum_is_wrong_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = _archive(tmp_path, "tool.tar.gz")
    monkeypatch.setattr(setup, "download", lambda _url, destination, _progress: shutil.copy(archive, destination))
    pin = setup.Artifact("1.0", "https://example.invalid/tool.tar.gz", "0" * 64)
    with pytest.raises(setup.SetupError, match="pinned checksum"):
        setup.stage_tool("tool", pin, "linux-x64", tmp_path / ".tools", _stamps(tmp_path), _progress(tmp_path))
    assert list((tmp_path / ".tools").iterdir()) == []


def test_python_packages_come_from_the_lock_and_added_ones_are_kept() -> None:
    command = setup.sync_command("uv", "python", dev=True)
    assert "--frozen" in command
    # Raiker installs its voice packages into the same environment.
    assert "--inexact" in command
    assert command[-2:] == ["--extra", "dev"]
    assert "--extra" not in setup.sync_command("uv", "python", dev=False)


def test_a_working_environment_is_kept_and_a_broken_one_is_left_to_its_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert setup.choose_python(tmp_path) == sys.executable
    python = setup.venv_python(tmp_path)
    python.parent.mkdir(parents=True)
    with pytest.raises(setup.SetupError, match="does not start"):
        setup.choose_python(tmp_path)
    monkeypatch.setattr(setup, "existing_python_version", lambda _python: (3, 10))
    with pytest.raises(setup.SetupError, match="uses Python 3.10"):
        setup.choose_python(tmp_path)
    assert python.parent.is_dir()
    monkeypatch.setattr(setup, "existing_python_version", lambda _python: (3, 13))
    assert setup.choose_python(tmp_path) == str(python)


def test_a_damaged_tool_is_fetched_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    archive = _archive(tmp_path, "tool.tar.gz")
    monkeypatch.setattr(setup, "download", lambda _url, destination, _progress: shutil.copy(archive, destination))
    pin = setup.Artifact("1.0", "https://example.invalid/tool.tar.gz", setup.digest_of(archive))

    def stage() -> Path:
        return setup.stage_tool("tool", pin, "linux-x64", tmp_path / ".tools", _stamps(tmp_path), _progress(tmp_path)) / "bin/tool"

    stage().unlink()
    assert stage().read_text(encoding="utf-8") == "tool"
    stage().write_text("", encoding="utf-8")
    assert stage().read_text(encoding="utf-8") == "tool"


def test_a_step_is_skipped_only_while_its_inputs_and_output_stand(tmp_path: Path) -> None:
    source, output = tmp_path / "src", tmp_path / "dist"
    source.mkdir()
    output.mkdir()
    (source / "a.ts").write_text("one", encoding="utf-8")
    stamps = setup.Stamps(tmp_path / ".tools/state.json")
    before = setup.fingerprint(tmp_path, ("src", "missing.json"), "node")
    assert not stamps.current("web-build", before, output)
    (output / "assets").mkdir()
    (output / "index.html").write_text("<script src=assets/a.js>", encoding="utf-8")
    (output / "assets/a.js").write_text("one", encoding="utf-8")
    stamps.record("web-build", before, output, contents=True)
    again = setup.Stamps(tmp_path / ".tools/state.json")
    assert again.current("web-build", before, output)
    (source / "b.ts").write_text("two", encoding="utf-8")
    assert not again.current("web-build", setup.fingerprint(tmp_path, ("src",), "node"), output)
    (output / "a-cache").write_text("added since", encoding="utf-8")
    assert again.current("web-build", before, output)
    # Same length, so only its contents tell.
    (output / "assets/a.js").write_text("two", encoding="utf-8")
    assert not again.current("web-build", before, output)
    (output / "assets/a.js").unlink()
    assert not again.current("web-build", before, output)
    shutil.rmtree(output)
    assert not again.current("web-build", before, output)


def test_repair_makes_every_step_run_again(tmp_path: Path) -> None:
    output = tmp_path / "dist"
    output.mkdir()
    (output / "main.js").write_text("one", encoding="utf-8")
    stamps = _stamps(tmp_path)
    stamps.record("desktop-build", "same", output)
    assert stamps.current("desktop-build", "same", output)
    stamps.forget()
    assert not stamps.current("desktop-build", "same", output)
    assert not _stamps(tmp_path).current("desktop-build", "same", output)


def test_an_electron_without_its_program_is_not_up_to_date(tmp_path: Path) -> None:
    package = tmp_path / "desktop/node_modules/electron"
    program = setup.electron_program(tmp_path)
    program.parent.mkdir(parents=True)
    for path in (program, package / "path.txt", package / "dist/version", package / "package.json"):
        path.write_text("x", encoding="utf-8")
    stamps = _stamps(tmp_path)
    stamps.record("electron", setup.fingerprint(package, ("package.json", "checksums.json")), package / "dist")
    assert setup.electron_current(tmp_path, stamps)
    (package / "path.txt").unlink()
    assert not setup.electron_current(tmp_path, stamps)
    (package / "path.txt").write_text("x", encoding="utf-8")
    program.unlink()
    assert not setup.electron_current(tmp_path, stamps)


def test_a_python_package_that_lost_a_file_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The installer compares versions, so it keeps a package whose files are gone."""
    for name in ("whole", "damaged", "emptied"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_bytes(b"x = 1\n")
        info = tmp_path / f"{name}-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0\n", encoding="utf-8")
        (info / "RECORD").write_text(f"{name}/__init__.py,sha256=x,6\n{name}-1.0.dist-info/RECORD,,\n", encoding="utf-8")
    (tmp_path / "damaged/__init__.py").unlink()
    (tmp_path / "emptied/__init__.py").write_text("", encoding="utf-8")
    probe = setup.PACKAGES_PROBE.replace("metadata.distributions()", f"metadata.distributions(path=[{str(tmp_path)!r}])")
    monkeypatch.setattr(setup, "PACKAGES_PROBE", probe)
    assert setup.damaged_packages(Path(sys.executable), dict(os.environ)) == ["damaged", "emptied"]


def test_a_damaged_record_means_the_steps_run_again(tmp_path: Path) -> None:
    record = tmp_path / "state.json"
    record.write_text("{not json", encoding="utf-8")
    assert setup.Stamps(record).values == {}


def test_every_build_input_exists() -> None:
    """A renamed file would drop out of the fingerprint and leave a stale build."""
    for name, inputs in setup.BUILD_INPUTS.items():
        for item in inputs:
            assert (ROOT / name / item).exists(), f"{name}/{item}"
        for config in (ROOT / name).glob("*.config.*"):
            if not config.name.startswith(("eslint", "playwright")):
                assert config.name in inputs, config.name


@pytest.mark.skipif(os.name == "nt" or shutil.which("bash") is None, reason="needs bash")
def test_activation_survives_an_awkward_folder_name(tmp_path: Path) -> None:
    root = tmp_path / "it's here"
    (root / ".venv/bin").mkdir(parents=True)
    (root / ".venv/bin/activate").write_text("", encoding="utf-8")
    node_home = root / ".tools/node"
    (node_home / "bin").mkdir(parents=True)
    activation = setup.write_activation(root, root / ".tools", node_home)
    first = subprocess.run(
        ["bash", "-c", '. "$1"; echo "${PATH%%:*}"', "bash", str(activation)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert first == str(node_home / "bin")


def test_voice_setup_finds_the_uv_that_setup_fetched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The environment has no pip and uv is not on PATH, so voice had no installer."""
    from raiker.voice import runtime

    name = "uv.exe" if sys.platform == "win32" else "uv"
    uv = tmp_path / ".tools/uv-1.0-any" / name
    uv.parent.mkdir(parents=True)
    uv.write_text("", encoding="utf-8")
    monkeypatch.setattr(runtime, "REQUIREMENTS", tmp_path / "requirements/voice.txt")
    monkeypatch.setattr(runtime, "_importable", lambda _module: False)
    monkeypatch.setattr(runtime.shutil, "which", lambda _name: None)
    assert runtime.install_command()[0] == str(uv)
