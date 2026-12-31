"""signal-cli, linked and run by Raiker for an owner who set neither up by hand.

Signal has no bot API. ``signal-cli`` joins the owner's account as a linked
device, the way Signal's desktop app does, and keeps the account's keys. Raiker
starts two things and nothing else: ``link``, which prints a one-time address
the owner's phone scans, and ``daemon``, which serves the linked account on a
loopback port. Both are a found executable with fixed arguments and no shell.

The one-time address is held in memory while it is shown and is never logged,
stored or put in an event. The daemon has no sign-in, so it is bound to
127.0.0.1 only; signal-cli itself refuses a foreign ``Host`` and any body that
is not JSON, which is what keeps a web page from using it.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from raiker.channels.qr import encode
from raiker.channels.secrets import signal_port
from raiker.execution.windows_system import system_program
from raiker.models.llama_cpp.process import _assign_to_job, _process_command

_LOG = logging.getLogger(__name__)

NUMBER = re.compile(r"\+[1-9][0-9]{6,14}")
_LINK_URI = re.compile(r"sgnl://linkdevice\?[A-Za-z0-9%&=_.,+/~-]{20,190}")
#: How long a code is offered. The phone can take a while; a forgotten one ends.
LINK_SECONDS = 300.0
#: A Java build of signal-cli can take this long to answer the first time.
START_SECONDS = 45.0
#: Where a desktop app, which inherits a short PATH, still finds an install.
_USUAL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/home/linuxbrew/.linuxbrew/bin")
#: All the child needs. Raiker's own environment can hold provider keys.
_ENVIRONMENT = (
    "PATH", "HOME", "USER", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
    "XDG_RUNTIME_DIR", "JAVA_HOME", "SYSTEMROOT", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)

#: A proxy set for the internet must not be asked about this computer.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))

LinkState = Literal["idle", "starting", "scan", "linked", "failed"]


def find_signal_cli() -> Path | None:
    found = shutil.which("signal-cli") or shutil.which("signal-cli", path=os.pathsep.join(_USUAL_FOLDERS))
    return Path(found) if found else None


def _environment() -> dict[str, str]:
    env = {name: os.environ[name] for name in _ENVIRONMENT if os.environ.get(name)}
    env["PATH"] = os.pathsep.join((env.get("PATH", ""), *_USUAL_FOLDERS)).strip(os.pathsep)
    return env


def _start(argv: list[str], output: Any) -> subprocess.Popen[bytes]:
    options: dict[str, Any] = {"start_new_session": True}
    if sys.platform == "win32":
        options = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    process = subprocess.Popen(  # noqa: S603 - a found executable, fixed arguments, no shell
        argv, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, env=_environment(), **options
    )
    if sys.platform == "win32":
        _assign_to_job(process)
    return process


def _stop(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        if sys.platform == "win32":
            # signal-cli is a batch file there: ending it alone leaves the
            # program it started linking, or holding the port.
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(  # noqa: S603 - fixed arguments, no shell
                    [system_program("taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
                    capture_output=True, check=False, timeout=10,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        with contextlib.suppress(OSError):
            process.terminate()
        try:
            process.wait(3)
        except subprocess.TimeoutExpired:
            with contextlib.suppress(OSError):
                process.kill()


@dataclass
class _Link:
    """One attempt to join the owner's account as a device."""

    state: LinkState = "starting"
    reason: str | None = None
    code: list[str] | None = None
    process: subprocess.Popen[bytes] | None = None


@dataclass
class _Daemon:
    process: subprocess.Popen[bytes]
    roots: set[str] = field(default_factory=set)
    ready: bool = False


class SignalHost:
    """The link attempt of each workspace, and the daemon of each linked number."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._links: dict[str, _Link] = {}
        self._daemons: dict[str, _Daemon] = {}
        self._version: tuple[str, str] | None = None

    # ── what is installed ────────────────────────────────────────────────────

    def _ask(self, *arguments: str) -> str | None:
        executable = find_signal_cli()
        if executable is None:
            return None
        try:
            done = subprocess.run(  # noqa: S603 - as in _start
                [str(executable), *arguments], stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=20, check=False, env=_environment(),
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return done.stdout if done.returncode == 0 else None

    def version(self) -> str | None:
        executable = find_signal_cli()
        if executable is None:
            return None
        key = str(executable.resolve())
        if self._version is None or self._version[0] != key:
            match = re.search(r"\d+(?:\.\d+)+", self._ask("--version") or "")
            if match is None:
                return None
            self._version = (key, match[0])
        return self._version[1]

    def accounts(self) -> list[str]:
        """Numbers signal-cli already holds on this computer, linked by hand or before."""
        try:
            rows = json.loads(self._ask("--output=json", "listAccounts") or "[]")
        except ValueError:
            return []
        numbers = [str(row.get("number") or "") for row in rows if isinstance(row, dict)]
        return [number for number in numbers if NUMBER.fullmatch(number)]

    # ── linking ──────────────────────────────────────────────────────────────

    def link(self, root: str, linked: Callable[[str], str | None]) -> str | None:
        """Begin linking; ``linked`` stores the number and returns a refusal or ``None``."""
        executable = find_signal_cli()
        if executable is None:
            return "signal_cli_missing"
        with self._lock:
            current = self._links.get(root)
            if current is not None and current.state in ("starting", "scan"):
                return None
            attempt = _Link()
            try:
                attempt.process = _start([str(executable), "link", "-n", "Raiker"], subprocess.PIPE)
            except OSError:
                return "signal_cli_failed"
            self._links[root] = attempt
        threading.Thread(
            target=self._follow, args=(attempt, linked), name="signal-link", daemon=True
        ).start()
        return None

    def _follow(self, attempt: _Link, linked: Callable[[str], str | None]) -> None:
        process = attempt.process
        if process is None or process.stdout is None:
            return
        expired = threading.Event()

        def give_up() -> None:
            expired.set()
            _stop(process)

        timer = threading.Timer(LINK_SECONDS, give_up)
        timer.daemon = True
        timer.start()
        number, reason = "", "signal_link_failed"
        try:
            for raw in process.stdout:
                line = raw.decode("utf-8", errors="replace").strip()
                if (uri := _LINK_URI.search(line)) is not None:
                    try:
                        attempt.code = encode(uri[0])
                    except ValueError:
                        break
                    attempt.state = "scan"
                elif "Associated with" in line and (match := NUMBER.search(line)):
                    number = match[0]
                elif "already exists" in line:
                    reason = "signal_already_linked"
                elif "timed out" in line.lower():
                    reason = "signal_link_expired"
        finally:
            timer.cancel()
            _stop(process)
            process.stdout.close()
            attempt.code = None
        if attempt.state == "idle":  # cancelled by the owner
            return
        refused = (linked(number) if number else ("signal_link_expired" if expired.is_set() else reason))
        attempt.reason = refused
        attempt.state = "failed" if refused else "linked"

    def cancel(self, root: str) -> None:
        with self._lock:
            attempt = self._links.pop(root, None)
        if attempt is not None and attempt.state in ("starting", "scan"):
            attempt.state, attempt.code = "idle", None
            if attempt.process is not None:
                _stop(attempt.process)

    def link_status(self, root: str) -> tuple[LinkState, str | None, list[str] | None]:
        attempt = self._links.get(root)
        return (attempt.state, attempt.reason, attempt.code) if attempt else ("idle", None, None)

    # ── the daemon ───────────────────────────────────────────────────────────

    def running(self, number: str) -> bool:
        daemon = self._daemons.get(number)
        return daemon is not None and daemon.ready and daemon.process.poll() is None

    def ensure(self, root: str, number: str) -> str | None:
        """Have the daemon for ``number`` answering. A reason code, or ``None``."""
        if not NUMBER.fullmatch(number):
            return "signal_not_linked"
        with self._lock:
            for other, held in list(self._daemons.items()):
                if other != number and root in held.roots:
                    self._release(root, other)
            daemon = self._daemons.get(number)
            if daemon is not None and daemon.process.poll() is None and daemon.ready:
                daemon.roots.add(root)
                return None
            executable = find_signal_cli()
            if executable is None:
                return "signal_cli_missing"
            folder = Path(root) / "logs" / "signal"
            folder.mkdir(parents=True, exist_ok=True)
            port = signal_port(number)
            self._reap(folder, port)
            # Whoever answers there already is not the program started here, and
            # would be sent the owner's messages.
            if not self._free(port):
                return "signal_port_in_use"
            log = folder / "daemon.log"
            argv = [
                str(executable), "--scrub-log", "--account", number, "daemon",
                "--http", f"127.0.0.1:{port}", "--no-receive-stdout",
                # Messages stay with Signal until the channel is on and listening.
                "--receive-mode", "on-connection",
                "--ignore-attachments", "--ignore-stories", "--ignore-avatars", "--ignore-stickers",
            ]
            handle = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                process = _start(argv, handle)
            except OSError:
                return "signal_cli_failed"
            finally:
                os.close(handle)
            daemon = self._daemons[number] = _Daemon(process, {root})
            # The port, not the number: this file outlives the process.
            (folder / "daemon.pid").write_text(json.dumps({"pid": process.pid, "port": port}), encoding="utf-8")
            until = time.monotonic() + START_SECONDS
            while time.monotonic() < until and process.poll() is None:
                if self._answers(port) and process.poll() is None:
                    daemon.ready = True
                    return None
                time.sleep(0.25)
            _stop(process)
            self._daemons.pop(number, None)
            return self._why(log)

    @staticmethod
    def _free(port: int) -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            if sys.platform != "win32":  # there it would allow a port in use
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind(("127.0.0.1", port))
            except OSError:
                return False
        return True

    @staticmethod
    def _answers(port: int) -> bool:
        try:
            with _DIRECT.open(f"http://127.0.0.1:{port}/api/v1/check", timeout=2) as answer:
                return bool(answer.status == 200)
        except OSError:
            return False

    @staticmethod
    def _why(log: Path) -> str:
        try:
            said = log.read_text(encoding="utf-8", errors="replace")[-8000:].lower()
        except OSError:
            said = ""
        if "not registered" in said or "authorization failed" in said:
            return "signal_not_linked"
        if "in use by another" in said:
            return "signal_cli_busy"
        if "address already in use" in said:
            return "signal_port_in_use"
        return "signal_cli_failed"

    @staticmethod
    def _reap(folder: Path, port: int) -> None:
        """Stop a daemon an earlier run left behind. A reused pid is left alone."""
        record = folder / "daemon.pid"
        try:
            pid = int(json.loads(record.read_text(encoding="utf-8"))["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        command = _process_command(pid) or ""
        if "signal-cli" in command and f"127.0.0.1:{port}" in command:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGTERM)
                for _ in range(20):
                    time.sleep(0.1)
                    if not _process_command(pid):
                        break
        record.unlink(missing_ok=True)

    def _release(self, root: str, number: str) -> None:
        daemon = self._daemons.get(number)
        if daemon is None:
            return
        daemon.roots.discard(root)
        if not daemon.roots:
            self._daemons.pop(number, None)
            _stop(daemon.process)
            (Path(root) / "logs" / "signal" / "daemon.pid").unlink(missing_ok=True)

    def release(self, root: str) -> None:
        """This workspace no longer uses Signal; a daemon nobody uses is stopped."""
        with self._lock:
            for number, daemon in list(self._daemons.items()):
                if root in daemon.roots:
                    self._release(root, number)


_HOST = SignalHost()


def signal_host() -> SignalHost:
    return _HOST
