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


def main() -> int:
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


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        _serve(Path(sys.argv[2]))
    else:
        raise SystemExit(main())
