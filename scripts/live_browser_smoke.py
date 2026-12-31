# SPDX-License-Identifier: Apache-2.0
"""Run the provider-free browser smoke against a disposable Raiker host."""

from __future__ import annotations

import json
import os
import secrets
import subprocess  # noqa: S404 - launch local test processes
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def _serve(workspace: Path) -> None:
    from raiker.api.app import create_app
    from raiker.api.server_runner import bind_local, serve

    app = create_app(workspace, ui_dir=ROOT / "web" / "dist", loopback_only=True)

    def stop_on_eof() -> None:
        sys.stdin.buffer.read()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            stop = getattr(app.state, "request_stop", None)
            if stop is not None:
                stop()
                return
            time.sleep(0.05)

    threading.Thread(target=stop_on_eof, daemon=True).start()
    with bind_local("127.0.0.1", 0) as listener:
        (workspace / "port").write_text(str(listener.getsockname()[1]), encoding="ascii")
        serve(app, listener)


def _ready(workspace: Path, host: subprocess.Popen[bytes]) -> str:
    deadline = time.monotonic() + 60
    opener = build_opener(ProxyHandler({}))
    last_error = "listener has not bound yet"
    while time.monotonic() < deadline and host.poll() is None:
        try:
            port = int((workspace / "port").read_text(encoding="ascii"))
            base = f"http://127.0.0.1:{port}"
            with opener.open(f"{base}/api/health", timeout=2) as response:
                health = json.load(response)
            if health.get("status") == "ok" and health.get("store") == "ok":
                return base
            last_error = f"health reports status={health.get('status')!r}, store={health.get('store')!r}"
        except (OSError, URLError, ValueError) as error:
            last_error = str(error)
        time.sleep(0.25)
    raise RuntimeError(f"Smoke host did not become healthy (exit={host.poll()}): {last_error}")


def _simplified_ui(workspace: Path, env: dict[str, str], first_launch: bool) -> int:
    """Run the provider-free release cases on a single fresh host, in fixture order."""
    token = secrets.token_urlsafe(24)
    (workspace / ".approval-fixture").write_text(token)
    env.update({
        "PYTHONPATH": str(ROOT),
        "RAIKER_FIXTURE_TOKEN": token,
        "RAIKER_LIVE_BASE": env["RAIKER_SMOKE_BASE"],
        "RAIKER_LIVE_OWNER": "Rahul",
        "RAIKER_LIVE_PASSWORD": env["RAIKER_SMOKE_PASSWORD"],
        "RAIKER_LIVE_WORKSPACE": str(workspace),
        "RAIKER_LIVE_PYTHON": sys.executable,
        "RAIKER_LIVE_SEED": str(ROOT / "scripts/live_approval_harness.py"),
        "RAIKER_LIVE_SHOTS": str(workspace / "shots"),
    })
    # First launch needs an unregistered workspace. The approval fixtures then
    # provide real owner sessions for the task-copy review cases.
    groups = [["first-launch-live"]] if first_launch else [
        ["all-pages-live", "--grep", "size budgets"],
        ["quiet-ui-.*-live", "--grep", "RT-QUI-(14|15|17|25|28|61|63|67) |UX-6 — the composer"],
        ["allow-with-limits-live"],
        ["beta-release-round-live", "--grep", "RT-BETA-(07|08|12) "],
    ]
    for cases in groups:
        result = subprocess.run(  # noqa: S603, S607 - pinned Playwright CLI
            ["node", "node_modules/@playwright/test/cli.js", "test", "--project=live", "--workers=1", *cases],
            cwd=ROOT / "web", env=env, timeout=300, check=False,
        )
        if result.returncode:
            return result.returncode
    return 0


def _run_host(*, first_launch: bool = False) -> int:
    if not (ROOT / "web" / "dist" / "index.html").is_file():
        raise SystemExit("Build the browser app first with npm --prefix web run build.")
    with tempfile.TemporaryDirectory(prefix="raiker-live-smoke-") as directory:
        workspace = Path(directory)
        with (workspace / "host.log").open("wb") as log:
            host = subprocess.Popen(  # noqa: S603 - launch this script in a private workspace
                [sys.executable, str(Path(__file__).resolve()), "--serve", directory],
                cwd=ROOT,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        succeeded = False
        try:
            env = {
                **os.environ,
                "RAIKER_SMOKE_BASE": _ready(workspace, host),
                "RAIKER_SMOKE_PASSWORD": "Smoke-" + secrets.token_urlsafe(24),
            }
            if sys.argv[1:] == ["--simplified-ui"]:
                succeeded = _simplified_ui(workspace.resolve(), env, first_launch) == 0
                return 0 if succeeded else 1
            result = subprocess.run(  # noqa: S603, S607 - local pinned Playwright CLI via Node
                ["node", "node_modules/@playwright/test/cli.js", "test", "--project=smoke"],
                cwd=ROOT / "web",
                env=env,
                timeout=180,
                check=False,
            )
            succeeded = result.returncode == 0
            return result.returncode
        finally:
            assert host.stdin is not None
            host.stdin.close()
            try:
                host.wait(timeout=15)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait(timeout=10)
            if not succeeded:
                print((workspace / "host.log").read_text(encoding="utf-8", errors="replace"), file=sys.stderr)


def main() -> int:
    if sys.argv[1:] == ["--simplified-ui"] and _run_host(first_launch=True):
        return 1
    return _run_host()


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        _serve(Path(sys.argv[2]))
    else:
        raise SystemExit(main())
