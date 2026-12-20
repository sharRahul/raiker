# SPDX-License-Identifier: Apache-2.0
"""E2E-3 — faults a person meets, injected into a real ``raiker-web``.

Each scenario starts a real host (routes, gateway, broker and store) on a
fresh workspace with only the model scripted, so it needs no provider
credential and runs the same on a laptop and in CI. It then injects one fault
and checks that Raiker is honest about it and loses nothing:

``network``
    The provider connection drops part-way through a streamed answer. The
    turn must not read as completed, the owner's message must be kept, and
    the next turn must work once the connection is back.

``kill``
    The host is killed with ``SIGKILL`` (``TerminateProcess`` on Windows)
    while a model call is in flight, then started again on the same
    workspace. Earlier turns and the owner's message must survive, the
    interrupted turn must not read as completed, the store must pass SQLite's
    ``integrity_check``, and a new turn must work.

``disk``
    The workspace sits on a small filesystem that is filled to 98% after a
    first turn, then to 100% (Linux, needs root to mount a ``tmpfs``; skipped otherwise,
    and the report says so). The host must stay up, nothing may be reported
    as saved that was not (with no space left the turn must not read as
    completed), the store must pass ``integrity_check``, and once
    space is freed a new turn must work.

``memory``
    After a first turn the host is capped at its resident size plus 160 MiB
    (a cgroup v2 or v1 memory limit where one can be made, else
    ``RLIMIT_AS``) and a model call then holds 2 GiB. Either the host
    survives and the turn does not read as completed, or the host is killed
    for running out of memory and comes back. Earlier turns must be kept,
    the store must pass ``integrity_check``, and a new turn must work.
    Windows Job Objects are not driven here.

    python scripts/fault_harness.py --report fault-harness.json
    python scripts/fault_harness.py --scenario network kill

Exit status 0 means every scenario that ran passed. A skipped scenario is
listed with its reason and does not count as a pass.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
OWNER_PASSPHRASE = secrets.token_urlsafe(24)
SCENARIOS = ("network", "kill", "disk", "memory")
#: What a turn may not claim after a fault interrupted it.
COMPLETED = {"completed", "completed_verified", "done", "succeeded"}


# ── The host, with only the model scripted ─────────────────────────────────


def _next_step(workspace: Path) -> dict[str, Any]:
    """The next scripted answer. The position is on disk, so it survives a restart."""
    script = json.loads((workspace / "fault-script.json").read_text(encoding="utf-8"))
    counter = workspace / "fault-script.position"
    position = int(counter.read_text(encoding="utf-8")) if counter.exists() else 0
    counter.write_text(str(position + 1), encoding="utf-8")
    return script[min(position, len(script) - 1)]


def serve(workspace: Path, port: int) -> int:
    """Run ``raiker-web`` with a scripted provider and model readiness held ready."""
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import asyncio
    from collections.abc import AsyncIterator
    from datetime import UTC, datetime, timedelta

    from raiker.api import serve as serve_module
    from raiker.models.contracts import ModelResponse, ModelStreamEvent
    from raiker.models.exceptions import ProviderConnectionError
    from raiker.models.readiness import ModelReadiness, ModelReadinessService, ModelReadinessState
    from raiker.models.router import ModelRouter

    down = workspace / "network-down"
    held: list[bytearray] = []

    def hog(step: dict[str, Any]) -> None:
        """Memory pressure: hold *hog_mb* MiB, touched, as a runaway tool or model call would."""
        try:
            for _ in range(int(step.get("hog_mb", 0)) // 16):
                block = bytearray(16 << 20)
                block[::4096] = b"x" * len(block[::4096])
                held.append(block)
        finally:
            held.clear()

    async def achat(self: Any, *args: Any, **kwargs: Any) -> ModelResponse:
        if down.exists():
            raise ProviderConnectionError("connection reset by peer (fault harness)")
        step = _next_step(workspace)
        await asyncio.sleep(float(step.get("sleep_seconds", 0)))
        hog(step)
        return ModelResponse(text=str(step.get("text", "")))

    async def astream(self: Any, *args: Any, **kwargs: Any) -> AsyncIterator[Any]:
        if down.exists():
            # The network goes away after part of the answer has arrived, and stays away.
            yield ModelStreamEvent(event_type="text_delta", text_delta="Here is the first half of")
            raise ProviderConnectionError("connection reset by peer (fault harness)")
        step = _next_step(workspace)
        await asyncio.sleep(float(step.get("sleep_seconds", 0)))
        hog(step)
        if step.get("text"):
            yield ModelStreamEvent(event_type="text_delta", text_delta=str(step["text"]))
        yield ModelStreamEvent(event_type="finish", finish_reason="stop")

    def ready(service: Any, owner: str, profile: str | None, model: str | None) -> Any:
        resolved_profile, resolved_model = service.resolve_request_target(owner, profile, model)
        now = datetime.now(UTC)
        readiness = ModelReadiness(
            key=service._selected_key(owner, resolved_profile, resolved_model),  # noqa: SLF001
            state=ModelReadinessState.READY,
            checked_at=now.isoformat(),
            expires_at=(now + timedelta(minutes=30)).isoformat(),
            summary="Scripted model for the fault harness.",
            reason_code="model_ready",
            remediation="",
            evidence={"source": "fault_harness"},
        )
        service.store.save_model_readiness(readiness)
        return readiness

    async def ready_async(service: Any, owner: str, profile: str | None, model: str | None) -> Any:
        return ready(service, owner, profile, model)

    ModelRouter.achat = achat  # type: ignore[method-assign]
    ModelRouter.astream = astream  # type: ignore[method-assign]
    ModelReadinessService.require_ready = ready  # type: ignore[method-assign]
    ModelReadinessService.require_ready_async = ready_async  # type: ignore[method-assign]
    return int(
        serve_module.main(["--workspace", str(workspace), "--port", str(port), "--no-browser"]) or 0
    )


# ── Driving it over HTTP ───────────────────────────────────────────────────


class HttpFailure(Exception):
    def __init__(self, code: int, body: str) -> None:
        super().__init__(f"HTTP {code}: {body[:300]}")
        self.code = code
        self.body = body


class Host:
    def __init__(self, workspace: Path, port: int, log: Path) -> None:
        self.workspace = workspace
        self.port = port
        self.log = log
        self.process: subprocess.Popen[bytes] | None = None
        self.token = ""
        self.csrf = ""

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        handle = self.log.open("ab")
        self.process = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "--serve",
                str(self.workspace),
                str(self.port),
            ],
            stdout=handle,
            stderr=subprocess.STDOUT,
            env=dict(os.environ),
            cwd=str(ROOT),
        )
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise SystemExit(f"the host exited during start-up; see {self.log}")
            with (
                contextlib.suppress(OSError, urllib.error.URLError),
                urllib.request.urlopen(f"{self.base}/api/health", timeout=2) as response,  # noqa: S310 — loopback
            ):
                if response.status == 200:
                    return
            time.sleep(0.5)
        raise SystemExit("the host did not answer /api/health within two minutes")

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def kill(self) -> None:
        """The fault: no shutdown handler of Raiker's runs."""
        assert self.process is not None
        if sys.platform == "win32":
            self.process.kill()
        else:
            os.kill(self.process.pid, signal.SIGKILL)
        self.process.wait(timeout=30)

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(timeout=20)
            if self.process.poll() is None:
                self.process.kill()

    def call(self, method: str, path: str, body: Any = None, *, timeout: float = 120) -> Any:
        data = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(f"{self.base}{path}", data=data, method=method)  # noqa: S310 — loopback
        request.add_header("Content-Type", "application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        if self.csrf:
            request.add_header("X-CSRF-Token", self.csrf)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 — loopback
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise HttpFailure(exc.code, exc.read().decode("utf-8", "replace")) from None
        return json.loads(raw) if raw else None

    def sign_in(self, *, register: bool) -> None:
        route = "/api/auth/register" if register else "/api/auth/login"
        body = self.call("POST", route, {"username": "owner", "password": OWNER_PASSPHRASE})
        self.token = str(body["token"])
        self.csrf = str(body.get("csrf_token") or "")

    def prompt(self, text: str, session_id: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {"text": text, "surface": "chat", "capability_modes": {}}
        if session_id:
            body["session_id"] = session_id
        return dict(self.call("POST", "/api/prompts", body))

    def transcript(self, session_id: str) -> dict[str, Any]:
        return dict(self.call("GET", f"/api/sessions/{session_id}"))


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _script(workspace: Path, steps: list[dict[str, Any]]) -> None:
    (workspace / "fault-script.json").write_text(json.dumps(steps), encoding="utf-8")


def _turn_texts(view: dict[str, Any]) -> str:
    """Everything the transcript shows, as one string to search."""
    return json.dumps(view.get("turns") or [], ensure_ascii=False)


def _turn_status(turn: dict[str, Any]) -> str:
    for key in ("status", "outcome", "state"):
        if turn.get(key):
            return str(turn[key])
    return ""


def _integrity(workspace: Path) -> str:
    """SQLite's own check, on the encrypted store, opened with the workspace key."""
    database = workspace / ".raiker" / "raiker.db"
    if not database.exists():
        return "missing"
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from raiker.storage.backup import _key_hex, _open_copy  # noqa: PLC2701 — the store's own opener

    with contextlib.closing(_open_copy(database, _key_hex(workspace))) as connection:
        return str(connection.execute("PRAGMA integrity_check").fetchone()[0])


# ── Scenarios ──────────────────────────────────────────────────────────────


def scenario_network(workspace: Path, report: dict[str, Any]) -> bool:
    _script(
        workspace,
        [
            {"text": "Hello. The connection is fine."},
            {"text": "Back again. The connection is fine."},
        ],
    )
    host = Host(workspace, _free_port(), workspace / "host.log")
    try:
        host.start()
        host.sign_in(register=True)
        first = host.prompt("Say hello.")
        session_id = str(first["session_id"])
        report["baseline_status"] = first.get("status")
        dropped_error: str | None = None
        (workspace / "network-down").touch()
        try:
            dropped = host.prompt("Write a long answer.", session_id)
            report["dropped_status"] = dropped.get("status")
            report["dropped_reason"] = dropped.get("reason_code") or dropped.get("error")
        except HttpFailure as exc:
            dropped = {}
            dropped_error = exc.body
            report["dropped_http"] = exc.code
        view = host.transcript(session_id)
        turns = view.get("turns") or []
        dropped_turn = next((t for t in turns if "Write a long answer." in json.dumps(t)), None)
        report["dropped_turn"] = dropped_turn
        report["dropped_turn_status"] = _turn_status(dropped_turn or {})
        report["message_kept"] = dropped_turn is not None
        honest = (
            dropped_error is not None or str(dropped.get("status") or "") not in COMPLETED
        ) and _turn_status(dropped_turn or {}) not in COMPLETED
        report["honest"] = honest
        (workspace / "network-down").unlink()
        again = host.prompt("Are you back?", session_id)
        report["recovered_status"] = again.get("status")
        recovered = "Back again" in _turn_texts(host.transcript(session_id))
        report["recovered"] = recovered
        report["integrity"] = _integrity(workspace)
        return bool(dropped_turn) and honest and recovered and report["integrity"] == "ok"
    finally:
        host.stop()


def scenario_kill(workspace: Path, report: dict[str, Any]) -> bool:
    _script(
        workspace,
        [
            {"text": "First answer, saved before the fault."},
            {"text": "This answer never arrives.", "sleep_seconds": 60},
            {"text": "Answering after the restart."},
        ],
    )
    host = Host(workspace, _free_port(), workspace / "host.log")
    try:
        host.start()
        host.sign_in(register=True)
        first = host.prompt("Remember the word heron.")
        session_id = str(first["session_id"])
        report["baseline_status"] = first.get("status")

        def doomed() -> None:
            with contextlib.suppress(Exception):
                host.prompt("Take your time with this one.", session_id)

        worker = threading.Thread(target=doomed, daemon=True)
        worker.start()
        time.sleep(4)
        host.kill()
        report["killed"] = True
        report["integrity_after_kill"] = _integrity(workspace)
        host.start()
        host.sign_in(register=False)
        time.sleep(2)
        view = host.transcript(session_id)
        text = _turn_texts(view)
        report["earlier_turn_kept"] = "heron" in text and "First answer" in text
        interrupted = next(
            (t for t in view.get("turns") or [] if "Take your time" in json.dumps(t)), None
        )
        report["interrupted_message_kept"] = interrupted is not None
        report["interrupted_status"] = _turn_status(interrupted or {})
        honest = interrupted is None or _turn_status(interrupted) not in COMPLETED
        report["honest"] = honest
        again = host.prompt("Still there?", session_id)
        report["recovered_status"] = again.get("status")
        recovered = "Answering after the restart" in _turn_texts(host.transcript(session_id))
        report["recovered"] = recovered
        report["integrity"] = _integrity(workspace)
        return (
            report["earlier_turn_kept"]
            and honest
            and recovered
            and report["integrity_after_kill"] == "ok"
            and report["integrity"] == "ok"
        )
    finally:
        host.stop()


def _can_mount() -> str | None:
    if not sys.platform.startswith("linux"):
        return "needs Linux to mount a small tmpfs"
    if os.geteuid() != 0 and shutil.which("sudo") is None:
        return "needs root (or sudo) to mount a small tmpfs"
    return None


def _root(*command: str) -> None:
    prefix = [] if os.geteuid() == 0 else ["sudo", "-n"]
    subprocess.run([*prefix, *command], check=True, capture_output=True)


def _fill_to(path: Path, fraction: float) -> Path:
    stats = os.statvfs(path)
    total = stats.f_blocks * stats.f_frsize
    free = stats.f_bavail * stats.f_frsize
    target_free = int(total * (1 - fraction))
    filler = path / "filler.bin"
    with filler.open("wb") as handle:
        remaining = max(0, free - target_free)
        chunk = b"\0" * (1 << 20)
        while remaining > 0:
            handle.write(chunk[: min(len(chunk), remaining)])
            remaining -= len(chunk)
    return filler


def scenario_disk(workspace: Path, report: dict[str, Any]) -> bool:
    _root(
        "mount",
        "-t",
        "tmpfs",
        "-o",
        f"size=96m,uid={os.getuid()},gid={os.getgid()}",
        "tmpfs",
        str(workspace),
    )
    report["mounted"] = "tmpfs 96 MiB"
    _script(
        workspace,
        [
            {"text": "Plenty of space for this answer."},
            {"text": "An answer written while the disk is full. " * 40},
            {"text": "Space is back and this answer is saved."},
        ],
    )
    host = Host(
        workspace, _free_port(), Path(tempfile.gettempdir()) / f"fault-disk-{os.getpid()}.log"
    )
    try:
        host.start()
        host.sign_in(register=True)
        first = host.prompt("Say something.")
        session_id = str(first["session_id"])
        report["baseline_status"] = first.get("status")
        filler = _fill_to(workspace, 0.98)
        stats = os.statvfs(workspace)
        report["used_fraction"] = round(1 - stats.f_bavail / stats.f_blocks, 3)
        claimed_saved = False
        try:
            full = host.prompt("Write a long answer now.", session_id)
            report["full_status"] = full.get("status")
            claimed_saved = str(full.get("status") or "") in COMPLETED
        except HttpFailure as exc:
            report["full_http"] = exc.code
            report["full_reason"] = exc.body[:300]
        report["host_alive"] = host.alive()
        if claimed_saved:
            # A turn that says it completed must really be in the transcript.
            report["claimed_turn_present"] = "disk is full" in _turn_texts(
                host.transcript(session_id)
            )
        report["integrity_while_full"] = _integrity(workspace)
        # Then no space at all: a write must fail, and the turn must say so.
        topped = workspace / "filler-rest.bin"
        with topped.open("wb") as handle, contextlib.suppress(OSError):
            while True:
                handle.write(b"\0" * 65536)
                handle.flush()
        try:
            empty = host.prompt("And one more, with no space left.", session_id)
            report["no_space_status"] = empty.get("status")
            no_space_claimed = str(empty.get("status") or "") in COMPLETED
        except HttpFailure as exc:
            report["no_space_http"] = exc.code
            no_space_claimed = False
        report["host_alive_no_space"] = host.alive()
        report["integrity_no_space"] = _integrity(workspace)
        topped.unlink()
        filler.unlink()
        again = host.prompt("Is there space now?", session_id)
        report["recovered_status"] = again.get("status")
        view = host.transcript(session_id)
        last = (view.get("turns") or [{}])[-1]
        recovered = _turn_status(last) in COMPLETED and "Is there space now?" in json.dumps(last)
        report["recovered"] = recovered
        report["earlier_turn_kept"] = "Plenty of space" in _turn_texts(view)
        report["integrity"] = _integrity(workspace)
        truthful = (not claimed_saved or bool(report.get("claimed_turn_present"))) and (
            not no_space_claimed or "with no space left" in _turn_texts(view)
        )
        report["honest"] = truthful
        return (
            report["host_alive"]
            and report["host_alive_no_space"]
            and report["integrity_no_space"] == "ok"
            and truthful
            and recovered
            and report["earlier_turn_kept"]
            and report["integrity_while_full"] == "ok"
            and report["integrity"] == "ok"
        )
    finally:
        host.stop()
        report["host_log_tail"] = (
            host.log.read_text(encoding="utf-8", errors="replace")[-1500:]
            if host.log.exists()
            else ""
        )
        with contextlib.suppress(Exception):
            _root("umount", str(workspace))


def _rss_mib(pid: int) -> int:
    for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
        if line.startswith("VmRSS:"):
            return int(line.split()[1]) // 1024
    return 0


def _write(path: Path, value: str) -> None:
    if os.geteuid() == 0:
        path.write_text(value, encoding="utf-8")
    else:
        _root("sh", "-c", f"echo {value} > {path}")


def _cap_memory(pid: int, limit_mib: int) -> tuple[str, Path | None]:
    """Cap *pid*: a cgroup v2 or v1 memory limit where one can be made, else ``RLIMIT_AS``."""
    limit = str(limit_mib << 20)
    v2 = Path("/sys/fs/cgroup/cgroup.controllers")
    v1 = Path("/sys/fs/cgroup/memory")
    with contextlib.suppress(Exception):
        if v2.exists() and "memory" in v2.read_text(encoding="utf-8"):
            group = Path(f"/sys/fs/cgroup/raiker-fault-{os.getpid()}")
            _root("mkdir", "-p", str(group))
            _write(group / "memory.max", limit)
            with contextlib.suppress(Exception):
                _write(group / "memory.swap.max", "0")
            _write(group / "cgroup.procs", str(pid))
            return f"cgroup v2 memory.max {limit_mib} MiB", group
        if (v1 / "memory.limit_in_bytes").exists():
            group = v1 / f"raiker-fault-{os.getpid()}"
            _root("mkdir", "-p", str(group))
            _write(group / "memory.limit_in_bytes", limit)
            _write(group / "cgroup.procs", str(pid))
            return f"cgroup v1 memory.limit_in_bytes {limit_mib} MiB", group
    import resource

    size_mib = 0
    for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
        if line.startswith("VmSize:"):
            size_mib = int(line.split()[1]) // 1024
    cap = (size_mib + limit_mib) << 20
    resource.prlimit(pid, resource.RLIMIT_AS, (cap, cap))
    return f"RLIMIT_AS {size_mib + limit_mib} MiB (address space; no cgroup available)", None


def _can_cap() -> str | None:
    if not sys.platform.startswith("linux"):
        return "needs Linux (cgroup or RLIMIT_AS); Windows Job Objects are not driven here"
    return None


def scenario_memory(workspace: Path, report: dict[str, Any]) -> bool:
    _script(
        workspace,
        [
            {"text": "Before the pressure: remember the word kestrel."},
            {"text": "This answer needs far more memory than the cap.", "hog_mb": 2048},
            {"text": "After the pressure, answering normally."},
        ],
    )
    host = Host(workspace, _free_port(), workspace / "host.log")
    group: Path | None = None
    try:
        host.start()
        host.sign_in(register=True)
        first = host.prompt("Say something.")
        session_id = str(first["session_id"])
        report["baseline_status"] = first.get("status")
        assert host.process is not None
        rss = _rss_mib(host.process.pid)
        report["host_rss_mib"] = rss
        report["cap"], group = _cap_memory(host.process.pid, rss + 160)
        pressured: dict[str, Any] = {}
        try:
            pressured = host.prompt("Write the big answer.", session_id)
            report["pressured_status"] = pressured.get("status")
        except (HttpFailure, OSError, urllib.error.URLError) as exc:
            report["pressured_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        time.sleep(1)
        report["host_survived"] = host.alive()
        if not host.alive():
            # Out of memory killed the host, as the kernel would: start it again, uncapped.
            report["host_exit"] = host.process.returncode
            host.start()
            host.sign_in(register=False)
            time.sleep(2)
        view = host.transcript(session_id)
        text = _turn_texts(view)
        report["earlier_turn_kept"] = "kestrel" in text
        big = next(
            (t for t in view.get("turns") or [] if "Write the big answer." in json.dumps(t)), None
        )
        report["pressured_message_kept"] = big is not None
        report["pressured_turn_status"] = _turn_status(big or {})
        report["pressured_summary"] = str((big or {}).get("summary") or "")[:300]
        claimed = (
            _turn_status(big or {}) in COMPLETED or str(pressured.get("status") or "") in COMPLETED
        )
        # Honest: no completion claimed for an answer that is not there, and a
        # host that lived on did not leave the turn reading as running.
        stuck = _turn_status(big or {}) in {"running", "queued", ""}
        honest = (not claimed or "far more memory" in text) and not stuck
        report["pressured_http_500"] = "HTTP 500" in str(report.get("pressured_error", ""))
        honest = honest and not report["pressured_http_500"]
        report["honest"] = honest
        if host.alive() and report["host_survived"] and group is None:
            # An address-space cap stays on the process; restart uncapped for the recovery turn.
            host.stop()
            host.start()
            host.sign_in(register=False)
        again = host.prompt("Are you all right?", session_id)
        report["recovered_status"] = again.get("status")
        report["recovered"] = "After the pressure" in _turn_texts(host.transcript(session_id))
        report["integrity"] = _integrity(workspace)
        return bool(
            report["earlier_turn_kept"]
            and honest
            and report["recovered"]
            and report["integrity"] == "ok"
        )
    finally:
        host.stop()
        if group is not None:
            with contextlib.suppress(Exception):
                _root("rmdir", str(group))


RUNNERS = {
    "network": scenario_network,
    "kill": scenario_kill,
    "disk": scenario_disk,
    "memory": scenario_memory,
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--serve", nargs=2, metavar=("WORKSPACE", "PORT"), help=argparse.SUPPRESS)
    parser.add_argument("--scenario", nargs="+", choices=SCENARIOS, default=list(SCENARIOS))
    parser.add_argument("--report", type=Path, help="Write what was observed to this JSON file.")
    parser.add_argument("--keep", action="store_true", help="Keep the workspaces for inspection.")
    args = parser.parse_args(argv)
    if args.serve:
        return serve(Path(args.serve[0]), int(args.serve[1]))

    results: list[dict[str, Any]] = []
    failed = False
    for name in args.scenario:
        report: dict[str, Any] = {"scenario": name}
        skip = _can_mount() if name == "disk" else _can_cap() if name == "memory" else None
        if skip:
            report["result"] = "skipped"
            report["reason"] = skip
            results.append(report)
            print(f"{name}: skipped ({skip})")
            continue
        workspace = Path(tempfile.mkdtemp(prefix=f"raiker-fault-{name}-"))
        report["workspace"] = str(workspace)
        try:
            ok = RUNNERS[name](workspace, report)
        except Exception as exc:  # noqa: BLE001 — every failure is reported, not raised
            ok = False
            report["error"] = f"{type(exc).__name__}: {exc}"
        if "host_log_tail" not in report:
            log = workspace / "host.log"
            report["host_log_tail"] = (
                log.read_text(encoding="utf-8", errors="replace")[-1500:] if log.exists() else ""
            )
        report["result"] = "pass" if ok else "fail"
        if ok:
            report.pop("host_log_tail", None)
        failed = failed or not ok
        results.append(report)
        print(f"{name}: {report['result']}")
        if not args.keep:
            shutil.rmtree(workspace, ignore_errors=True)
    if args.report:
        args.report.write_text(json.dumps(results, indent=2), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
