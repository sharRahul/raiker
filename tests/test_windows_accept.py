"""A client that hangs up before it is accepted must not stop the listener."""

from __future__ import annotations

import asyncio
import importlib
import socket
import struct
import sys
from typing import Any

import pytest

from raiker.api import server_runner
from raiker.api.windows_accept import PatientAccept, client_left, loop_factory


class _Listener:
    def __init__(self) -> None:
        self.number = 5

    def fileno(self) -> int:
        return self.number


class _Connection:
    closed = False

    def close(self) -> None:
        self.closed = True


def _error(winerror: int) -> OSError:
    error = OSError(22, "The specified network name is no longer available")
    error.winerror = winerror  # type: ignore[attr-defined,unused-ignore]
    return error


def _accepting(listener: Any) -> tuple[PatientAccept, list[asyncio.Future[Any]]]:
    loop = asyncio.get_running_loop()
    attempts: list[asyncio.Future[Any]] = []

    def accept() -> asyncio.Future[Any]:
        attempts.append(loop.create_future())
        return attempts[-1]

    return PatientAccept(loop, listener, accept), attempts


def test_a_client_that_left_is_skipped_and_the_next_one_is_served() -> None:
    async def run() -> None:
        pending, attempts = _accepting(_Listener())
        for code in (64, 1236, 10053, 10054):
            attempts[-1].set_exception(_error(code))
            await asyncio.sleep(0)
            assert not pending.done()
        attempts[-1].set_result(("connection", "address"))
        assert await pending == ("connection", "address")
        assert len(attempts) == 5

    asyncio.run(run())


def test_a_fault_of_the_listener_itself_is_reported() -> None:
    async def run() -> None:
        pending, attempts = _accepting(_Listener())
        attempts[-1].set_exception(_error(10038))
        with pytest.raises(OSError):
            await pending
        assert len(attempts) == 1

        listener = _Listener()
        pending, attempts = _accepting(listener)
        listener.number = -1
        attempts[-1].set_exception(_error(64))
        with pytest.raises(OSError):
            await pending

    asyncio.run(run())


def test_stopping_cancels_the_wait_and_closes_a_late_connection() -> None:
    async def run() -> None:
        pending, attempts = _accepting(_Listener())
        pending.cancel()
        assert attempts[-1].cancelled()

        pending, attempts = _accepting(_Listener())
        connection = _Connection()
        attempts[-1].set_result((connection, "address"))
        pending.cancel()
        await asyncio.sleep(0)
        assert connection.closed
        assert pending.cancelled()

    asyncio.run(run())


def test_only_the_client_leaving_counts() -> None:
    assert client_left(_error(64))
    assert not client_left(_error(995))
    assert not client_left(ValueError())
    assert not client_left(None)


def test_the_host_uses_this_loop() -> None:
    assert server_runner.loop_factory is loop_factory
    assert (loop_factory() is None) == (sys.platform != "win32")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own event loop")
def test_windows_still_answers_after_an_accept_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    proactor: Any = importlib.import_module("asyncio.windows_events").IocpProactor
    real = proactor.accept
    failures = iter([64, 10054])

    def accept(self: Any, listener: socket.socket) -> Any:
        code = next(failures, None)
        if code is None:
            return real(self, listener)
        failed = asyncio.get_running_loop().create_future()
        failed.set_exception(_error(code))
        return failed

    monkeypatch.setattr(proactor, "accept", accept)

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            writer.write(await reader.readexactly(4))
            await writer.drain()
        except (OSError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def run() -> None:
        server = await asyncio.start_server(answer, "127.0.0.1", 0)
        address = server.sockets[0].getsockname()
        for _ in range(100):
            # No linger: closing resets the connection at once.
            with socket.create_connection(address, timeout=5) as client:
                client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("hh", 1, 0))
        reader, writer = await asyncio.wait_for(asyncio.open_connection(*address), 10)
        writer.write(b"ping")
        assert await asyncio.wait_for(reader.readexactly(4), 10) == b"ping"
        writer.close()
        server.close()
        await server.wait_closed()

    with asyncio.Runner(loop_factory=loop_factory()) as runner:
        runner.run(run())
