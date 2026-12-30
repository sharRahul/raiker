# SPDX-License-Identifier: Apache-2.0
"""Install every dependency a source checkout of Raiker needs, at pinned versions.

Started by ``setup-raiker.sh`` or ``setup-raiker.ps1``, which fetch the pinned uv
and a Python and then hand over to this file. It uses the standard library only,
because it runs before anything is installed.

What it does, in order:

1. fetches the Node.js named in ``scripts/toolchain-lock.json`` and checks its
   SHA-256, so the computer's own Node.js version does not matter;
2. installs the Python packages exactly as ``uv.lock`` records them;
3. installs the web and desktop packages with ``npm ci`` and builds both;
4. builds the sandbox runner when Rust is present;
5. checks that what it installed can start.

Running it again is how to update after ``git pull``: a step is skipped while its
inputs have not changed and every file it made is still there, whole. ``--repair``
skips nothing. Neither touches the owner's data. Tools go to ``.tools/`` in the checkout; nothing is
written to shell start-up files or system folders. The full output of the last run
is in ``.tools/setup.log``.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import zipfile
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO

ROOT = Path(__file__).resolve().parents[1]
MINIMUM_PYTHON = (3, 11)
WINDOWS = os.name == "nt"

#: Fetched into the desktop packages after they are installed.
ELECTRON_FETCHED = ("electron/dist/", "electron/path.txt")
#: What each Node build reads. ``node_modules`` and the output are not inputs.
BUILD_INPUTS = {
    "web": ("package.json", "package-lock.json", "index.html", "vite.config.ts",
            "svelte.config.js", "tsconfig.json", "src", "public", "scripts"),
    "desktop": ("package.json", "package-lock.json", "tsconfig.json", "src", "static"),
}
RUNNER_INPUTS = ("Cargo.toml", "Cargo.lock", ".cargo", "raiker-command-protocol",
                 "raiker-command-runner", "raiker-command-supervisor")

#: Raiker's own code runs from a folder that is not the checkout, because
#: background commands do too: an environment where ``import raiker`` only works
#: from the checkout starts, and then loses every background command. FTS5 is
#: checked because the store refuses to open without it.
#: It makes a store there, encrypted and with every table, and opens it again.
INSTALL_PROBE = """
import raiker.cli.main, raiker.api.app, sqlcipher3
from pathlib import Path
from raiker.storage.sqlite import SQLiteStore
connection = sqlcipher3.connect(":memory:")
connection.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
for _ in range(2):
    store = SQLiteStore(Path.cwd())
    assert store.list_channel_pairings() == []
assert not (Path.cwd() / ".raiker/raiker.db").read_bytes().startswith(b"SQLite format 3")
"""

#: Names each installed package with a file missing or of another size than its
#: own record says. The installer compares versions only, so it would keep one.
#: Compiled files are left out: Python makes them again. Raiker itself is the checkout.
PACKAGES_PROBE = """
import csv, os
import importlib.metadata as metadata
for package in metadata.distributions():
    name = package.metadata["Name"]
    if name.lower() == "raiker":
        continue
    # Not package.files: from Python 3.12 on it leaves out the files that are gone.
    for path, _digest, size in csv.reader((package.read_text("RECORD") or "").splitlines()):
        if path.endswith(".pyc") or path.rpartition("/")[2] in ("RECORD", "INSTALLER", "REQUESTED", "direct_url.json"):
            continue
        try:
            found = os.stat(package.locate_file(path)).st_size
        except OSError:
            found = -1
        if found < 0 or (size and found != int(size)):
            print(name)
            break
"""

#: Raised when what a step makes, or how its files are listed, changes here:
#: every finished step then runs once more.
STATE_VERSION = "2"


class SetupError(RuntimeError):
    """A failure whose message tells the reader what to do."""


@dataclass(frozen=True)
class Artifact:
    version: str
    url: str
    sha256: str


_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
#: Lines of a failed command shown on screen; the log has all of them.
TAIL_LINES = 20
DOWNLOAD_ATTEMPTS = 3
#: How long the Setup window has to appear; the first start of a new Electron is slow.
WINDOW_SECONDS = 30


def wants_every_line(environ: dict[str, str]) -> bool:
    """CI keeps the full output: its log is the only record of a failure there."""
    return any(environ.get(name, "").lower() not in ("", "0", "false") for name in ("CI", "GITHUB_ACTIONS"))


def elapsed(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole}s" if whole < 60 else f"{whole // 60}m {whole % 60:02d}s"


class Progress:
    """Numbered steps, with one line that is rewritten while a step runs.

    On a terminal the line shows the time so far and the command's latest output.
    Elsewhere each step prints one line when it starts and one when it ends.
    Every command's full output goes to the log; the end of it is shown when a
    command fails. ``verbose`` prints the output as it arrives instead.
    """

    def __init__(self, total: int, log: Path, *, verbose: bool = False, stream: IO[str] | None = None) -> None:
        self.total = total
        self.log = log
        self.verbose = verbose
        self.stream = sys.stdout if stream is None else stream
        self.live = self.stream.isatty() and not verbose
        self.number = 0
        self._label = ""
        self._detail = ""
        self._note = ""
        self._attention = False
        self._started = 0.0
        self._drawn = 0
        #: The end of what a failed command printed.
        self.last_output: list[str] = []
        log.parent.mkdir(parents=True, exist_ok=True)
        # A proxy address in a tool's output can hold a password.
        with contextlib.suppress(FileNotFoundError):
            log.unlink()
        os.close(os.open(log, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))

    def _write_log(self, text: str) -> None:
        with self.log.open("a", encoding="utf-8") as sink:
            sink.write(text)

    def _erase(self) -> None:
        # Spaces and not an escape code: older Windows consoles print the code.
        if self._drawn:
            self.stream.write("\r" + " " * self._drawn + "\r")
            self._drawn = 0

    def _draw(self) -> None:
        if not self.live:
            return
        width = max(20, shutil.get_terminal_size().columns - 1)
        text = f"  [{self.number}/{self.total}] {self._label} ({elapsed(time.monotonic() - self._started)})"
        if self._detail:
            text += f"  {self._detail}"
        text = text[:width]
        self.stream.write("\r" + text + " " * max(0, self._drawn - len(text)))
        self._drawn = len(text)
        self.stream.flush()

    def _print(self, text: str) -> None:
        self._erase()
        self.stream.write(text + "\n")
        self.stream.flush()

    @contextlib.contextmanager
    def step(self, label: str) -> Iterator[None]:
        self.number += 1
        self._label, self._detail, self._note, self._attention = label, "", "", False
        self._started = time.monotonic()
        self._write_log(f"\n==> [{self.number}/{self.total}] {label}\n")
        place = f"[{self.number}/{self.total}] {label}"
        if self.live:
            self._draw()
        else:
            self._print(f"→ {place}")
        try:
            yield
        except BaseException:
            self._print(f"✗ {place} ({elapsed(time.monotonic() - self._started)})")
            raise
        self._print(f"{'!' if self._attention else '✓'} {place} ({self._note or elapsed(time.monotonic() - self._started)})")

    def note(self, text: str, *, attention: bool = False) -> None:
        """What the finished line says instead of the time, such as "up to date"."""
        self._note = text
        self._attention = attention

    def wait(self, detail: str, work: Callable[[], None]) -> None:
        """Do *work* in Python while the line keeps moving."""
        failure: list[BaseException] = []

        def attempt() -> None:
            try:
                work()
            except BaseException as exc:
                failure.append(exc)

        worker = threading.Thread(target=attempt, daemon=True)
        worker.start()
        while worker.is_alive():
            self._detail = detail
            self._draw()
            worker.join(0.1)
        self._detail = ""
        if failure:
            raise failure[0]

    def _line(self, line: str) -> None:
        line = _ANSI.sub("", line).rstrip()
        if not line:
            return
        self._write_log(line + "\n")
        if self.verbose:
            self._print(f"  {line}")
        # One column per character, so the line never wraps and leaves a trail.
        self._detail = "".join(c for c in line.strip() if " " <= c <= "~")

    def run(self, command: Sequence[str], *, env: dict[str, str] | None = None, cwd: Path = ROOT,
            detail: Callable[[], str] | None = None, report: bool = True) -> int:
        """Run *command* behind the current step and return its exit code.

        ``report=False`` leaves a failure to the caller, who may try again.
        """
        self._write_log(f"$ {' '.join(command)}\n")
        tail: deque[str] = deque(maxlen=TAIL_LINES)
        # No input: a question asked behind the status line could not be seen.
        process = subprocess.Popen(
            list(command), cwd=cwd, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            encoding="utf-8", errors="replace",
        )

        def read() -> None:
            assert process.stdout is not None
            # Text mode turns a bare carriage return into a line end, so a
            # redrawn progress bar arrives as lines.
            for line in process.stdout:
                self._line(line)
                if line.strip():
                    tail.append(_ANSI.sub("", line).rstrip())

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            while process.poll() is None:
                if detail is not None:
                    self._detail = detail()
                self._draw()
                time.sleep(0.1)
        except KeyboardInterrupt:
            process.terminate()
            process.wait()
            raise
        # Bounded: a helper the command left running can hold its output open.
        reader.join(timeout=5)
        self._detail = ""
        if process.returncode != 0:
            self.last_output = list(tail)
        if process.returncode != 0 and report and not self.verbose:
            self._erase()
            for line in tail:
                self._print(f"    {line}")
        return process.returncode


class EventProgress(Progress):
    """The same steps as one JSON object per line, for the Setup window to draw.

    ``desktop/src/sourceSetup.ts`` reads them.
    """

    def __init__(self, labels: Sequence[str], log: Path) -> None:
        super().__init__(len(labels), log, stream=io.StringIO())
        self._ids = {label: f"install-{number}" for number, label in enumerate(labels, 1)}
        self._shown = ""
        self._emit("manifest", stages=[{"id": key, "title": label} for label, key in self._ids.items()])

    @staticmethod
    def _emit(kind: str, **fields: object) -> None:
        print(json.dumps({"type": kind, **fields}), flush=True)

    @contextlib.contextmanager
    def step(self, label: str) -> Iterator[None]:
        stage = self._ids[label]
        self._emit("stage", id=stage, state="running", detail="")
        self._shown = ""
        try:
            with super().step(label):
                yield
        except SetupError:
            self._emit("stage", id=stage, state="failed", detail="")
            raise
        self._emit("stage", id=stage, state="skipped" if self._attention else "done",
                   detail=self._note[:1].upper() + self._note[1:])

    def _draw(self) -> None:
        if self._detail and self._detail != self._shown:
            self._shown = self._detail
            self._emit("activity", id=self._ids[self._label], line=self._detail)

    def _line(self, line: str) -> None:
        super()._line(line)
        if line.strip():
            self._emit("log", line=_ANSI.sub("", line).rstrip())

    def failed(self, cause: str) -> None:
        self._emit("failed", cause=cause, detail="\n".join(self.last_output))

    def complete(self, notes: Sequence[tuple[str, str]]) -> None:
        self._emit("complete", notes=[{"label": label, "text": text} for label, text in notes])


def window_can_open(environ: dict[str, str], *, terminal: bool, system: str) -> bool:
    """Whether setup should carry on in Raiker's window: only for someone at this computer."""
    if not terminal or wants_every_line(environ) or environ.get("SSH_CONNECTION") or environ.get("SSH_TTY"):
        return False
    return system != "linux" or bool(environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY"))


def electron_program(root: Path) -> Path:
    dist = root / "desktop/node_modules/electron/dist"
    if WINDOWS:
        return dist / "electron.exe"
    return dist / ("Electron.app/Contents/MacOS/Electron" if sys.platform == "darwin" else "electron")


def open_window(root: Path, tools: Path, command: Sequence[str], env: dict[str, str]) -> bool:
    """Hand the rest of setup to the Setup window; False when it did not open."""
    with tempfile.TemporaryDirectory(prefix="raiker-setup-") as folder:
        opened = Path(folder) / "opened"
        options: dict[str, object] = (
            {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)}
            if WINDOWS else {"start_new_session": True})
        # Run as Electron, not as the Node.js inside it, whatever this shell says.
        env = {k: v for k, v in env.items() if k != "ELECTRON_RUN_AS_NODE"}
        try:
            window = subprocess.Popen(  # type: ignore[call-overload]
                [str(electron_program(root)), str(root / "desktop"),
                 "--raiker-setup-command", json.dumps(list(command)), "--raiker-setup-opened", str(opened)],
                cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, **options)
        except OSError:
            return False
        deadline = time.monotonic() + WINDOW_SECONDS
        while time.monotonic() < deadline:
            if opened.exists():
                return True
            if window.poll() is not None:
                return opened.exists()
            time.sleep(0.1)
        # Two setups must not run at once: the terminal takes over from here.
        window.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):
            window.wait(timeout=5)
        return False


def current_target(system: str | None = None, machine: str | None = None) -> str:
    system = system or platform.system()
    machine = (machine or platform.machine()).lower()
    names = {"Darwin": "darwin", "Linux": "linux", "Windows": "win32"}
    arches = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}
    if system not in names or machine not in arches:
        raise SetupError(f"There are no pinned tools for {system} on {machine}.")
    return f"{names[system]}-{arches[machine]}"


def read_pin(lock: dict, tool: str, target: str) -> Artifact:
    entry = lock[tool]
    artifact = entry["artifacts"].get(target)
    if artifact is None:
        raise SetupError(f"{tool} {entry['version']} is not pinned for {target}.")
    return Artifact(entry["version"], artifact["url"], artifact["sha256"])


def digest_of(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def download(url: str, destination: Path, progress: Progress) -> None:
    # curl and not urllib: it uses the system's certificates and proxy settings,
    # which a freshly unpacked Python does not know about.
    curl = shutil.which("curl")
    if curl is None:
        raise SetupError("curl is needed to download the pinned tools. Install curl and run this again.")

    def received() -> str:
        size = destination.stat().st_size if destination.exists() else 0
        return f"{destination.name}  {size / 1_000_000:.1f} MB"

    # Repeated here and not with --retry: with it, the curl in macOS exits 0
    # after failing to connect.
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        code = progress.run(
            [curl, "-fsSL", "--connect-timeout", "15", "--speed-limit", "1024",
             "--speed-time", "30", "-o", str(destination), url],
            detail=received, report=attempt == DOWNLOAD_ATTEMPTS,
        )
        if code == 0:
            return
        if attempt < DOWNLOAD_ATTEMPTS:
            time.sleep(attempt)
    raise SetupError(f"Could not download {url}. Check the connection and run this again.")


def fetch(name: str, pin: Artifact, staging: Path, progress: Progress) -> Path:
    """Download *pin* into *staging*, check it, and return its unpacked folder."""
    archive = staging / pin.url.rsplit("/", 1)[-1]
    download(pin.url, archive, progress)
    actual = digest_of(archive)
    if actual != pin.sha256:
        raise SetupError(
            f"The {name} download does not match its pinned checksum "
            f"(got {actual}). It was not installed."
        )
    tree = staging / f"{name}-tree"
    progress.wait(f"unpacking {name}", lambda: unpack(archive, tree))
    return tree


def unpack(archive: Path, destination: Path) -> None:
    """Unpack *archive* and drop the single folder that wraps its contents."""
    destination.mkdir()
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(destination)  # noqa: S202 - the checksum was verified
    else:
        with tarfile.open(archive) as bundle:
            bundle.extractall(destination, filter="data")
    children = list(destination.iterdir())
    if len(children) == 1 and children[0].is_dir():
        wrapped = destination.with_name(destination.name + "-inner")
        children[0].rename(wrapped)
        destination.rmdir()
        wrapped.rename(destination)


def stage_tool(name: str, pin: Artifact, target: str, tools: Path, stamps: Stamps, progress: Progress) -> Path:
    """The folder holding *name* at its pinned version, fetched when missing or damaged."""
    entry = tools / f"{name}-{pin.version}-{target}"
    if stamps.current(name, pin.sha256, entry):
        progress.note("up to date")
        return entry
    tools.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=tools) as staging:
        tree = fetch(name, pin, Path(staging), progress)
        put_in_place(tree, entry, Path(staging))
    stamps.record(name, pin.sha256, entry)
    return entry


def put_in_place(tree: Path, entry: Path, staging: Path) -> None:
    """Rename *tree* to *entry* once it is complete, so an interrupted run leaves no half tool."""
    if entry.exists():
        entry.rename(staging / "replaced")
    tree.rename(entry)


def stage_rust(lock: dict, target: str, tools: Path, stamps: Stamps, progress: Progress) -> Path:
    """The pinned Rust, put together from the three parts that a build needs."""
    pins = {name: read_pin(lock, name, target) for name in ("rustc", "cargo", "rust-std")}
    entry = tools / f"rust-{pins['rustc'].version}-{target}"
    value = " ".join(pin.sha256 for pin in pins.values())
    if stamps.current("rust", value, entry):
        return entry
    tools.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".staging-", dir=tools) as staging:
        whole = Path(staging) / "rust"
        whole.mkdir()
        for name, pin in pins.items():
            tree = fetch(name, pin, Path(staging), progress)
            # Each archive keeps its files in a folder named after the part.
            for part in (child for child in tree.iterdir() if child.is_dir()):
                shutil.copytree(part, whole, symlinks=True, dirs_exist_ok=True, copy_function=os.replace)
        put_in_place(whole, entry, Path(staging))
    stamps.record("rust", value, entry)
    return entry


def rust_environment(rust: Path, tools: Path, env: dict[str, str]) -> dict[str, str]:
    """Only the pinned Rust, whatever this computer's own Rust is set up to do."""
    ours = {k: v for k, v in env.items() if not k.startswith(("CARGO", "RUST"))}
    ours["CARGO_HOME"] = str(tools / "cargo-home")
    ours["PATH"] = f"{rust / 'bin'}{os.pathsep}{env.get('PATH', '')}"
    return ours


def compiler_works(env: dict[str, str]) -> bool:
    """Whether this computer can link a program, which Rust leaves to the system."""
    if WINDOWS:
        vswhere = Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"),
                       "Microsoft Visual Studio/Installer/vswhere.exe")
        if not vswhere.exists():
            return False
        part = "ARM64" if current_target().endswith("arm64") else "x86.x64"
        found = subprocess.run(
            [str(vswhere), "-latest", "-products", "*", "-property", "installationPath",
             "-requires", f"Microsoft.VisualStudio.Component.VC.Tools.{part}"],
            check=False, capture_output=True, text=True)
        return found.returncode == 0 and bool(found.stdout.strip())
    # macOS has a `cc` without a compiler behind it, and running that opens a dialog.
    if sys.platform == "darwin" and subprocess.run(
            ["/usr/bin/xcode-select", "-p"], check=False, capture_output=True).returncode != 0:
        return False
    compiler = shutil.which("cc", path=env.get("PATH"))
    if compiler is None:
        return False
    with tempfile.TemporaryDirectory(prefix="raiker-setup-") as folder:
        # A program that uses the C library: a compiler without its headers cannot link Rust either.
        return subprocess.run(
            [compiler, "-x", "c", "-", "-o", str(Path(folder) / "probe")], check=False, env=env,
            input=b"#include <stdio.h>\nint main(void) { return puts(\"\") < 0; }\n", capture_output=True,
        ).returncode == 0


def compiler_remedy(target: str, has: Callable[[str], str | None] = shutil.which) -> str:
    """What to run to get a compiler. Setup never asks for an administrator itself."""
    if target.startswith("darwin"):
        return "Run `xcode-select --install`, click Install, and wait for it to finish."
    if target.startswith("win32"):
        extra = " --add Microsoft.VisualStudio.Component.VC.Tools.ARM64" if target.endswith("arm64") else ""
        return ("Install Microsoft's C++ Build Tools, a download of several GB: `winget install "
                "Microsoft.VisualStudio.BuildTools --override \"--wait --passive --add "
                f"Microsoft.VisualStudio.Workload.VCTools{extra} --includeRecommended\"`.")
    for manager, command in (
        ("apt-get", "sudo apt-get install build-essential"),
        ("dnf", "sudo dnf install gcc"),
        ("pacman", "sudo pacman -S base-devel"),
        ("zypper", "sudo zypper install gcc"),
    ):
        if has(manager):
            return f"Run `{command}`."
    return "Install gcc and the C library's development files with your system's package manager."


def fingerprint(base: Path, names: Iterable[str], *extra: str) -> str:
    """One digest over the files *names* cover, so an unchanged step can be skipped."""
    total = hashlib.sha256()
    for item in (STATE_VERSION, *extra):
        total.update(item.encode() + b"\0")
    for name in names:
        path = base / name
        files = sorted(p for p in path.rglob("*") if p.is_file()) if path.is_dir() else [path]
        for file in files:
            if file.is_file():
                total.update(file.relative_to(base).as_posix().encode() + b"\0")
                total.update(digest_of(file).encode() + b"\0")
    return total.hexdigest()


def files_in(output: Path, contents: bool, skip: Sequence[str] = ()) -> dict[str, str]:
    """Every file of *output*, by its size or, with *contents*, by its digest."""
    found: dict[str, str] = {}
    for folder, _folders, names in os.walk(output):
        for name in names:
            path = Path(folder, name)
            key = path.relative_to(output).as_posix()
            if not key.startswith(tuple(skip)):
                found[key] = known_as(path, contents)
    return found


def known_as(path: Path, contents: bool) -> str:
    try:
        if path.is_symlink():
            return f"-> {os.readlink(path)}"
        return digest_of(path) if contents else str(path.stat().st_size)
    except OSError:
        return "missing"


class Stamps:
    """What each finished step last ran with, and the files it left.

    A step is current only while its inputs are the same and each of those files
    is still there, whole. Files added since are fine: tools keep caches beside
    them. A lost or damaged record means "run it".
    """

    def __init__(self, path: Path) -> None:
        self.path = path
        self.values: dict[str, str] = {}
        with contextlib.suppress(OSError, ValueError):
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.values = loaded

    def current(self, step: str, value: str, output: Path) -> bool:
        if self.values.get(step) != value or not output.is_dir():
            return False
        try:
            listed = json.loads(self._listing(step).read_text(encoding="utf-8"))
            contents, files = bool(listed["contents"]), dict(listed["files"])
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return bool(files) and all(known_as(output / name, contents) == was for name, was in files.items())

    def record(self, step: str, value: str, output: Path | None = None, *,
               contents: bool = False, skip: Sequence[str] = ()) -> None:
        if output is not None:
            self._write(self._listing(step), {"contents": contents, "files": files_in(output, contents, skip)})
        self.values[step] = value
        self._write(self.path, self.values, indent=2)

    def forget(self) -> None:
        """Make every step run again."""
        self.values = {}
        self._write(self.path, self.values)

    def _listing(self, step: str) -> Path:
        return self.path.parent / "made" / f"{step}.json"

    @staticmethod
    def _write(path: Path, value: object, indent: int | None = None) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(value, indent=indent) + "\n", encoding="utf-8")
        temporary.replace(path)


def run(progress: Progress, command: Sequence[str], *, env: dict[str, str], cwd: Path = ROOT, failure: str) -> None:
    if progress.run(command, env=env, cwd=cwd) != 0:
        raise SetupError(f"{failure} The full output is in {progress.log}")


def venv_python(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")


def existing_python_version(python: Path) -> tuple[int, int] | None:
    if not python.exists():
        return None
    completed = subprocess.run(
        [str(python), "-c", "import sys; print(*sys.version_info[:2])"],
        check=False, capture_output=True, text=True,
    )
    try:
        major, minor = completed.stdout.split()
        return int(major), int(minor)
    except ValueError:
        return None


def choose_python(root: Path) -> str:
    """The interpreter uv should build with; an environment that already works is kept.

    uv deletes and recreates an environment whose Python differs from the one it
    is given. That would drop what the owner added to it, so a usable one is
    passed back as it is and an unusable one is theirs to remove.
    """
    python = venv_python(root)
    if not (root / ".venv").exists():
        return sys.executable
    version = existing_python_version(python)
    if version is None or version < MINIMUM_PYTHON:
        found = "does not start" if version is None else f"uses Python {version[0]}.{version[1]}"
        raise SetupError(
            f"The existing .venv {found}, and Raiker needs Python 3.11 or newer. "
            "Rename or delete the .venv folder and run this again."
        )
    return str(python)


def sync_command(uv: str, python: str, *, dev: bool, check: bool = False) -> list[str]:
    # --frozen: install what uv.lock records and never re-resolve on this computer.
    # --inexact: keep packages the owner added, such as Raiker's voice packages.
    command = [uv, "sync", "--frozen", "--inexact", "--python", python]
    if dev:
        command += ["--extra", "dev"]
    if check:
        command.append("--check")
    return command


def damaged_packages(python: Path, env: dict[str, str]) -> list[str]:
    """Installed packages that lost a file. None when the environment cannot say."""
    if not python.exists():
        return []
    found = subprocess.run([str(python), "-I", "-c", PACKAGES_PROBE], check=False, env=env,
                           capture_output=True, text=True)
    return sorted(set(found.stdout.split())) if found.returncode == 0 else []


def drop_superseded_sqlcipher(progress: Progress, uv: str, python: Path, env: dict[str, str]) -> bool:
    """Remove ``sqlcipher3-wheels``, which installs the same module as ``sqlcipher3``.

    Left in place its older files win or lose by install order. Removing it also
    deletes files the newer package shares, so the caller reinstalls that one.
    """
    if not python.exists():
        return False
    found = subprocess.run(
        [uv, "pip", "show", "--quiet", "--python", str(python), "sqlcipher3-wheels"],
        check=False, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    if found.returncode != 0:
        return False
    run(progress, [uv, "pip", "uninstall", "--python", str(python), "sqlcipher3-wheels"],
        env=env, failure="The old sqlcipher3-wheels package could not be removed.")
    return True


def node_paths(node_home: Path) -> tuple[Path, Path]:
    """The Node program and npm's own script, which avoids ``npm.cmd`` on Windows."""
    if WINDOWS:
        return node_home / "node.exe", node_home / "node_modules/npm/bin/npm-cli.js"
    return node_home / "bin/node", node_home / "lib/node_modules/npm/bin/npm-cli.js"


def write_activation(root: Path, tools: Path, node_home: Path) -> Path:
    """One file that puts this checkout's Python and Node.js first in a shell.

    The environment's own ``activate`` runs first and saves PATH, so its
    ``deactivate`` undoes the Node.js entry as well.
    """
    if WINDOWS:
        target = tools / "activate.ps1"
        quoted = [str(p).replace("'", "''") for p in (root / ".venv/Scripts/Activate.ps1", node_home)]
        target.write_text(f". '{quoted[0]}'\n$env:PATH = '{quoted[1]};' + $env:PATH\n", encoding="utf-8-sig")
        return target
    target = tools / "activate"
    quoted = [str(p).replace("'", "'\\''") for p in (root / ".venv/bin/activate", node_home / "bin")]
    target.write_text(f". '{quoted[0]}'\nPATH='{quoted[1]}':\"$PATH\"\nexport PATH\n", encoding="utf-8")
    return target


def node_steps(
    progress: Progress, name: str, root: Path, node: Path, npm: Path, stamps: Stamps, env: dict[str, str]
) -> None:
    folder = root / name
    with progress.step(f"{name.capitalize()} packages"):
        packages = fingerprint(folder, (".npmrc", "package.json", "package-lock.json"), str(node))
        if stamps.current(f"{name}-packages", packages, folder / "node_modules"):
            progress.note("up to date")
        else:
            run(progress, [str(node), str(npm), "ci", "--no-audit", "--no-fund"], cwd=folder, env=env,
                failure=f"The {name} packages could not be installed.")
            # Electron's own program is fetched after this, and checked by its own step.
            stamps.record(f"{name}-packages", packages, folder / "node_modules", skip=ELECTRON_FETCHED)
    with progress.step(f"{name.capitalize()} build"):
        sources = fingerprint(folder, BUILD_INPUTS[name], str(node))
        if stamps.current(f"{name}-build", sources, folder / "dist"):
            progress.note("up to date")
        else:
            run(progress, [str(node), str(npm), "run", "build"], cwd=folder, env=env,
                failure=f"The {name} build failed.")
            stamps.record(f"{name}-build", sources, folder / "dist", contents=True)


def electron_current(root: Path, stamps: Stamps) -> bool:
    package = root / "desktop/node_modules/electron"
    return (electron_program(root).is_file() and (package / "path.txt").is_file()
            and stamps.current("electron", fingerprint(package, ("package.json", "checksums.json")), package / "dist"))


def electron_step(progress: Progress, root: Path, node: Path, stamps: Stamps, env: dict[str, str]) -> None:
    """Fetch the desktop window's own program, which ``npm ci`` does not.

    Electron 42 and later has no install script: it downloads on first use, and
    Raiker opens the program directly, so that first use never comes. Its
    installer checks the download against the checksums inside the package.
    """
    folder = root / "desktop"
    package = folder / "node_modules/electron"
    with progress.step("Desktop window (Electron)"):
        if electron_current(root, stamps):
            progress.note("up to date")
            return
        # Its installer keeps a copy whose version file is right, whole or not.
        shutil.rmtree(package / "dist", ignore_errors=True)
        (package / "path.txt").unlink(missing_ok=True)
        run(progress, [str(node), "node_modules/electron/install.js"], cwd=folder, env=env,
            failure="Electron could not be downloaded. Add --no-desktop to set up without the window.")
        if not electron_program(root).is_file():
            raise SetupError("Electron was downloaded but its program is missing. "
                             "Run setup again, or add --no-desktop to set up without the window.")
        stamps.record("electron", fingerprint(package, ("package.json", "checksums.json")), package / "dist")


def runner_step(progress: Progress, root: Path, python: Path, lock: dict, stamps: Stamps,
                env: dict[str, str], *, rebuild: bool = False) -> str | None:
    """Build the sandbox runner; return what the reader still has to do, if anything.

    It never fails setup: without a runner everything but Build's commands works.
    """
    script = str(root / "scripts/build_native_runner.py")
    tools = root / ".tools"
    target = current_target()
    remedy = "Build cannot run commands until the sandbox runner is built. "
    with progress.step("Sandbox runner"):
        sources = runner_sources(root, lock)
        if not rebuild and runner_current(root, python, stamps, sources, env):
            progress.note("up to date")
            return None
        # Before the download, which is useless without one.
        if not compiler_works(env):
            progress.note("skipped, needs a C compiler", attention=True)
            return f"{remedy}It needs a C compiler. {compiler_remedy(target)} Then run setup again."
        try:
            rust = stage_rust(lock, target, tools, stamps, progress)
        except SetupError as exc:
            progress.note("not built", attention=True)
            return f"{remedy}{exc}"
        if progress.run([str(python), script], cwd=root, env=rust_environment(rust, tools, env)) != 0:
            progress.note("not built", attention=True)
            return remedy + f"The reason is in {progress.log}; run setup again once it is fixed."
        stamps.record("runner", sources)
    return None


def runner_sources(root: Path, lock: dict) -> str:
    return fingerprint(root / "native", RUNNER_INPUTS, lock["rustc"]["version"])


def runner_current(root: Path, python: Path, stamps: Stamps, sources: str, env: dict[str, str]) -> bool:
    # A runner that setup did not build has no stamp, and is kept while it is intact.
    if stamps.values.get("runner", sources) != sources or not python.exists():
        return False
    return subprocess.run(
        [str(python), str(root / "scripts/build_native_runner.py"), "--check"], check=False, cwd=root, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def verify(progress: Progress, python: Path, env: dict[str, str]) -> None:
    with progress.step("Check that Raiker starts"), \
            tempfile.TemporaryDirectory(prefix="raiker-setup-") as elsewhere:
        run(progress, [str(python), "-c", INSTALL_PROBE], cwd=Path(elsewhere), env=env,
            failure="Raiker was installed but does not start.")


def clean_environment(node_home: Path | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"}}
    env["UV_NO_CONFIG"] = "1"
    if node_home is not None:
        folder = node_home if WINDOWS else node_home / "bin"
        env["PATH"] = f"{folder}{os.pathsep}{env.get('PATH', '')}"
    return env


def check(root: Path, uv: str, *, dev: bool, desktop: bool) -> int:
    """Report what setup would do. Changes nothing; 1 when anything is out of date."""
    lock = json.loads((root / "scripts/toolchain-lock.json").read_text(encoding="utf-8"))
    target = current_target()
    tools = root / ".tools"
    pin = read_pin(lock, "node", target)
    node_home = tools / f"node-{pin.version}-{target}"
    node, _npm = node_paths(node_home)
    stamps = Stamps(tools / "state.json")
    python = venv_python(root)
    env = clean_environment(None)
    results = {f"Node.js {pin.version}": stamps.current("node", pin.sha256, node_home)}
    results["Python packages"] = python.exists() and subprocess.run(
        sync_command(uv, str(python), dev=dev, check=True), check=False, cwd=root, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ).returncode == 0 and not damaged_packages(python, env)
    for name in ("web", "desktop") if desktop else ("web",):
        folder = root / name
        results[f"{name.capitalize()} packages"] = stamps.current(
            f"{name}-packages", fingerprint(folder, (".npmrc", "package.json", "package-lock.json"), str(node)),
            folder / "node_modules")
        results[f"{name.capitalize()} build"] = stamps.current(
            f"{name}-build", fingerprint(folder, BUILD_INPUTS[name], str(node)), folder / "dist")
    if desktop:
        results["Desktop window"] = electron_current(root, stamps)
    results["Sandbox runner"] = runner_current(root, python, stamps, runner_sources(root, lock), env)
    for label, ok in results.items():
        print(f"{'✓' if ok else '✗'} {label}: {'up to date' if ok else 'needs setup'}")
    return 0 if all(results.values()) else 1


def install(root: Path, uv: str, options: argparse.Namespace) -> int:
    """Install or update everything.

    What the desktop window needs comes first, so that the window can open and
    show the rest. Inside the window (``--events``) those steps are left out:
    they would replace the Electron that is running.
    """
    lock = json.loads((root / "scripts/toolchain-lock.json").read_text(encoding="utf-8"))
    target = current_target()
    tools = root / ".tools"
    base_python = choose_python(root)
    stamps = Stamps(tools / "state.json")
    # Inside the window, the terminal that opened it has already forgotten them.
    if options.repair and not options.events:
        stamps.forget()
    python = venv_python(root)
    began = time.monotonic()
    desktop = not options.no_desktop
    environ = dict(os.environ)
    pin = read_pin(lock, "node", target)
    node_label = f"Node.js {pin.version}"

    progress: Progress
    if options.events:
        progress = EventProgress(
            [node_label, "Python packages", "Web packages", "Web build", "Sandbox runner", "Check that Raiker starts"],
            tools / "setup.log")
    else:
        progress = Progress(9 if desktop else 6, tools / "setup.log",
                            verbose=options.verbose or wants_every_line(environ))
    try:
        with progress.step(node_label):
            node_home = stage_tool("node", pin, target, tools, stamps, progress)
        node, npm = node_paths(node_home)
        env = clean_environment(node_home)

        if desktop and not options.events:
            node_steps(progress, "desktop", root, node, npm, stamps, env)
            electron_step(progress, root, node, stamps, env)
            if (not options.terminal and not options.verbose
                    and window_can_open(environ, terminal=sys.stdout.isatty(), system=sys.platform)):
                print("→ Opening the Raiker window", flush=True)
                command = [sys.executable, "-I", str(root / "scripts/setup_raiker.py"), "--uv", uv, "--events",
                           *(["--dev"] if options.dev else []), *(["--repair"] if options.repair else [])]
                if open_window(root, tools, command, env):
                    print("\nSetup continues in the Raiker window. You can close this terminal.")
                    return 0
                print("! The window did not open, so setup continues here.")

        with progress.step("Python packages"):
            command = sync_command(uv, base_python, dev=options.dev)
            if drop_superseded_sqlcipher(progress, uv, python, env):
                command += ["--reinstall-package", "sqlcipher3"]
            if options.repair:
                # Fetched again too: uv's own copy may be what is damaged.
                command += ["--reinstall", "--no-cache"]
            else:
                for package in damaged_packages(python, env):
                    command += ["--reinstall-package", package]
            run(progress, command, env=env, failure="The Python packages could not be installed.")
        node_steps(progress, "web", root, node, npm, stamps, env)
        pending = runner_step(progress, root, python, lock, stamps, env, rebuild=options.repair)
        verify(progress, python, env)
    except SetupError as exc:
        if isinstance(progress, EventProgress):
            progress.failed(str(exc))
        raise
    activation = write_activation(root, tools, node_home)
    if isinstance(progress, EventProgress):
        progress.complete([("Sandbox runner", pending)] if pending else [])
        return 0

    print(f"\n✓ Raiker is installed. It took {elapsed(time.monotonic() - began)}.")
    if pending:
        print(f"! {pending}")
    source = f". '{activation}'" if WINDOWS else f"source {activation.relative_to(root)}"
    start = "raiker-app" if desktop else "raiker-web --no-browser"
    print(f"\nTo start it, from {root}:\n\n  {source}\n  {start}\n")
    if desktop:
        launcher = activation.parent.parent / (".venv/Scripts/raiker-app.exe" if WINDOWS else ".venv/bin/raiker-app")
        print("Or add it to your applications menu, and start it from there:\n\n"
              f"  {launcher.relative_to(root)} desktop install\n")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # A legacy Windows code page cannot print the arrows and must not stop setup.
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(  # type: ignore[union-attr]
                encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="setup-raiker", description="Install or update Raiker in this source checkout.")
    parser.add_argument("--dev", action="store_true", help="also install the test and lint tools")
    parser.add_argument("--no-desktop", action="store_true",
                        help="skip the desktop window, for a server or WSL2")
    parser.add_argument("--check", action="store_true",
                        help="report what is out of date and change nothing in the installation")
    parser.add_argument("--repair", action="store_true",
                        help="install and build everything again; your Raiker data is not touched")
    parser.add_argument("--verbose", action="store_true",
                        help="show every line the installers print, as they print it")
    parser.add_argument("--terminal", action="store_true",
                        help="stay in this terminal instead of opening the Raiker window")
    parser.add_argument("--events", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--uv", required=True, help=argparse.SUPPRESS)
    options = parser.parse_args(argv)
    desktop = not options.no_desktop
    try:
        if options.check:
            return check(ROOT, options.uv, dev=options.dev, desktop=desktop)
        # Stopped by the Setup window: tidy up as for Ctrl-C.
        signal.signal(signal.SIGTERM, signal.default_int_handler)
        return install(ROOT, options.uv, options)
    except KeyboardInterrupt:
        print("\nSetup was stopped. Run it again to carry on where it left off.", file=sys.stderr)
        return 130
    except SetupError as exc:
        print(f"\nsetup-raiker: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
