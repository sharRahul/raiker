# SPDX-License-Identifier: Apache-2.0
"""Run the Build recovery suite against a disposable Raiker and its own owner.

    python scripts/build_recovery.py                       # offline, seconds
    python scripts/build_recovery.py --real llama3:latest,qwen3.5:9b-mlx
    python scripts/build_recovery.py --hold                # keep it open to look at

Offline, the models are ``live_ollama_standin.py`` on a free port: the first
refuses tools, the second calls them, and the suite can stop the service or make
it fail. The Raiker under test is pointed at that port and never at 11434.

``--real`` uses the Ollama already running on this computer, with the text-only
model first. The suite then skips the cases that stop the service, because that
service is the owner's.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess  # noqa: S404 - launch local test processes
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

OFFLINE = ["text-only:latest", "tool-caller:latest"]


class Service:
    """The stand-in, on one port for its whole life, that can really go away."""

    def __init__(self) -> None:
        import live_ollama_standin as standin

        self.native = standin.Native(text_only=frozenset(OFFLINE[:1]))
        self.handler = standin._handler(OFFLINE, None, self.native)
        self.port = 0
        self.server: ThreadingHTTPServer | None = None
        self.start()

    def start(self) -> None:
        if self.server is None:
            self.server = ThreadingHTTPServer(("127.0.0.1", self.port), self.handler)
            self.port = self.server.server_address[1]
            threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def _control(service: Service) -> ThreadingHTTPServer:
    """``POST /up``, ``/down``, ``/fail`` or ``/work`` changes what the models do."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib name
            return

        def do_POST(self) -> None:  # noqa: N802 - stdlib name
            action = self.path.strip("/")
            if action in {"up", "down"}:
                service.start() if action == "up" else service.stop()
            elif action in {"fail", "work"}:
                service.native.failing = action == "fail"
            self.send_response(204)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def _serve(workspace: Path) -> None:
    origin = os.environ.get("RAIKER_RECOVERY_OLLAMA")
    if origin:
        from raiker.models import registry

        packaged = registry._read_config_text
        registry._read_config_text = lambda path: packaged(path).replace(  # type: ignore[assignment]
            "http://127.0.0.1:11434", origin
        )
    from live_browser_smoke import _serve as serve

    serve(workspace)


def _repository(folder: Path, readme: str) -> None:
    folder.mkdir(parents=True)
    (folder / "README.md").write_text(readme, encoding="utf-8")
    for command in (
        ["git", "init", "-q", "-b", "main"],
        ["git", "add", "-A"],
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-qm", "start"],
    ):
        subprocess.run(command, cwd=folder, check=True)  # noqa: S603, S607 - fixed git commands


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--real", default="", help="text-only model, then tool-calling model")
    parser.add_argument("--hold", action="store_true", help="wait for Enter or a stop file instead of testing")
    args, playwright = parser.parse_known_args(argv)
    models = [name.strip() for name in args.real.split(",") if name.strip()] or OFFLINE
    if len(models) != 2:
        parser.error("--real needs two models")
    if not (ROOT / "web" / "dist" / "index.html").is_file():
        raise SystemExit("Build the browser app first with npm --prefix web run build.")
    from live_browser_smoke import _ready

    service = None if args.real else Service()
    control = _control(service) if service is not None else None
    with (
        tempfile.TemporaryDirectory(prefix="raiker-recovery-") as directory,
        tempfile.TemporaryDirectory(prefix="raiker-recovery-projects-") as projects,
    ):
        workspace = Path(directory).resolve()
        # The conversation's folder and the repository each hold a README.
        (workspace / "README.md").write_text(f"workspace-{secrets.token_hex(4)}\n", encoding="utf-8")
        repository = workspace / "demo-repo"
        _repository(repository, f"repository-{secrets.token_hex(4)}\n")
        env = {
            **os.environ,
            "RAIKER_RECOVERY_REPO": str(repository),
            # Projects get folders here, not in the owner's own projects folder.
            "RAIKER_PROJECTS_HOME": projects,
            "RAIKER_RECOVERY_MODELS": ",".join(models),
            "RAIKER_RECOVERY_PASSWORD": "Recovery-" + secrets.token_urlsafe(24),
        }
        # Never the owner's Signal: the host under test finds a stand-in first.
        import signal_cli_standin

        signal_cli = signal_cli_standin.install(workspace / "stand-ins")
        env["PATH"] = os.pathsep.join((str(signal_cli.parent), env.get("PATH", "")))
        env["RAIKER_RECOVERY_SIGNAL"] = str(signal_cli.parent)
        for name in ("RAIKER_SIGNAL_ACCOUNT", "RAIKER_SIGNAL_HTTP_URL", "RAIKER_CHANNEL_EGRESS_ALLOWLIST"):
            env.pop(name, None)
        if service is not None and control is not None:
            env["RAIKER_RECOVERY_OLLAMA"] = f"http://127.0.0.1:{service.port}"
            env["RAIKER_RECOVERY_CONTROL"] = f"http://127.0.0.1:{control.server_address[1]}"
        with (workspace / "host.log").open("wb") as log:
            host = subprocess.Popen(  # noqa: S603 - launch this script in a private workspace
                [sys.executable, str(Path(__file__).resolve()), "--serve", directory],
                cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=log, stderr=subprocess.STDOUT,
            )
        code = 1
        try:
            env["RAIKER_RECOVERY_BASE"] = _ready(workspace, host)
            if args.hold:
                state = {key: value for key, value in env.items() if key.startswith("RAIKER_RECOVERY_")}
                (workspace / "recovery.json").write_text(json.dumps(state), encoding="utf-8")
                print(workspace / "recovery.json", flush=True)
                while not (workspace / "stop").exists() and host.poll() is None:
                    time.sleep(0.5)
                return 0
            code = subprocess.run(  # noqa: S603, S607 - local pinned Playwright CLI via Node
                ["node", "node_modules/@playwright/test/cli.js", "test", "--project=recovery",
                 # One host and one owner: the specs take turns.
                 "--workers=1", *playwright],
                cwd=ROOT / "web", env=env, timeout=1800 if args.real else 300, check=False,
            ).returncode
            return code
        finally:
            assert host.stdin is not None
            host.stdin.close()
            try:
                host.wait(timeout=15)
            except subprocess.TimeoutExpired:
                host.kill()
                host.wait(timeout=10)
            if code and not args.hold:
                print((workspace / "host.log").read_text(encoding="utf-8", errors="replace")[-6000:], file=sys.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--serve":
        _serve(Path(sys.argv[2]))
    else:
        raise SystemExit(main(sys.argv[1:]))
