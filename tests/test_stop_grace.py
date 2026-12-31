# SPDX-License-Identifier: Apache-2.0
"""Quitting does not wait without limit for an answer a model is still giving."""

from __future__ import annotations

import asyncio
import contextlib
import threading
import time
import urllib.request

import pytest
from fastapi import FastAPI

from raiker.api import server_runner


def test_a_running_request_does_not_hold_up_a_stop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(server_runner, "STOP_GRACE_SECONDS", 1)
    app = FastAPI()
    asked = threading.Event()

    @app.get("/slow")
    async def slow() -> None:
        asked.set()
        await asyncio.sleep(60)

    with server_runner.bind_local("127.0.0.1", 0) as listener:
        # Queue the client connection while the server thread starts its event loop.
        listener.listen()
        url = f"http://127.0.0.1:{listener.getsockname()[1]}/slow"
        server = threading.Thread(target=server_runner.serve, args=(app, listener), daemon=True)
        server.start()

        def ask() -> None:
            with contextlib.suppress(OSError):
                urllib.request.urlopen(url, timeout=30).read()  # noqa: S310 — loopback

        threading.Thread(target=ask, daemon=True).start()
        assert asked.wait(10)
        began = time.monotonic()
        app.state.request_stop()
        server.join(15)
        assert not server.is_alive()
        assert time.monotonic() - began < 10


def test_every_listener_carries_the_limit() -> None:
    assert server_runner._config(None).timeout_graceful_shutdown == server_runner.STOP_GRACE_SECONDS
