# SPDX-License-Identifier: Apache-2.0
"""A stand-in ``signal-cli`` for tests: it links, lists and serves, and reaches nobody.

``install(folder)`` writes a ``signal-cli`` program there. Files beside it steer
and record it: ``mode`` (``fresh``, ``known``, ``expire``, ``unregistered``),
``scanned`` (the phone has scanned the code), ``calls.jsonl`` and ``sent.jsonl``.
"""

from __future__ import annotations

import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

NUMBER = "+15559990000"
URI = "sgnl://linkdevice?uuid=AbCdEf0123456789&pub_key=BQabcdefghijklmnopqrstuvwxyz0123456789"


def install(folder: Path, number: str = NUMBER) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "number").write_text(number, encoding="utf-8")
    (folder / "mode").write_text("fresh", encoding="utf-8")
    if sys.platform == "win32":
        # A batch file that starts the real program, as signal-cli's own is there.
        program = folder / "signal-cli.bat"
        program.write_text(
            f'@echo off\n"{sys.executable}" "{Path(__file__).resolve()}" "%~dp0signal-cli" %*\n', encoding="utf-8"
        )
        return program
    program = folder / "signal-cli"
    program.write_text(
        f"#!/bin/sh\nexec '{sys.executable}' '{Path(__file__).resolve()}' \"$(dirname \"$0\")/signal-cli\" \"$@\"\n",
        encoding="utf-8",
    )
    program.chmod(0o755)
    return program


def _record(folder: Path, name: str, row: object) -> None:
    with (folder / name).open("a", encoding="utf-8") as out:
        out.write(json.dumps(row) + "\n")


def _serve(folder: Path, address: str) -> None:
    class Daemon(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib name
            return

        def do_GET(self) -> None:  # noqa: N802 - stdlib name
            self.send_response(200)
            if self.path.startswith("/api/v1/events"):
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                while True:
                    self.wfile.write(b":\n\n")
                    self.wfile.flush()
                    time.sleep(1)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802 - stdlib name
            asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            _record(folder, "sent.jsonl", asked)
            body = json.dumps({"jsonrpc": "2.0", "id": asked.get("id"), "result": {"timestamp": 1_730_000_000_999}})
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

    host, port = address.split(":")
    server = ThreadingHTTPServer((host, int(port)), Daemon)
    server.daemon_threads = True
    server.serve_forever()


def main(argv: list[str]) -> int:
    folder, args = Path(argv[0]).resolve().parent, argv[1:]
    _record(folder, "calls.jsonl", {"args": args, "env": sorted(os.environ)})
    mode = (folder / "mode").read_text(encoding="utf-8")
    number = (folder / "number").read_text(encoding="utf-8")
    if "--version" in args:
        print("signal-cli 0.14.11")
    elif "listAccounts" in args:
        print(json.dumps([{"number": number}] if mode == "known" else []))
    elif "link" in args:
        print(URI, flush=True)
        until = time.monotonic() + 60
        while time.monotonic() < until and mode != "expire":
            if (folder / "scanned").exists():
                print(f"Associated with: {number}", flush=True)
                return 0
            time.sleep(0.05)
        print("Link request timed out, please try again.", flush=True)
        return 3
    elif "daemon" in args:
        if mode == "unregistered":
            print(f"User {number} is not registered.", flush=True)
            return 1
        _serve(folder, args[args.index("--http") + 1])
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
