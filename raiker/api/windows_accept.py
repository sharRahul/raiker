"""Keep listening on Windows when a client hangs up before it is accepted.

Python's Windows event loop closes the listening socket when one accept fails.
A client that resets its connection while it waits to be accepted causes such a
failure, so a single dropped connection left the host running with nothing
listening. Here that failure belongs to the client that left, and the listener
waits for the next one. Any other failure is passed on unchanged.
"""

from __future__ import annotations

import asyncio
import socket
import sys
from collections.abc import Callable
from typing import Any

#: The client left: name no longer available, connection aborted, aborted, reset.
_CLIENT_LEFT = frozenset({64, 1236, 10053, 10054})


def client_left(error: BaseException | None) -> bool:
    """Whether an accept failed because of the client, not the listener."""
    return isinstance(error, OSError) and getattr(error, "winerror", None) in _CLIENT_LEFT


class PatientAccept(asyncio.Future[Any]):
    """One accept that starts again when the waiting client has left."""

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        listener: socket.socket,
        accept: Callable[[], asyncio.Future[Any]],
    ) -> None:
        super().__init__(loop=loop)
        self._listener = listener
        self._accept = accept
        self._attempt: asyncio.Future[Any] | None = None
        self._start()

    def _start(self) -> None:
        self._attempt = self._accept()
        self._attempt.add_done_callback(self._finished)

    def _finished(self, attempt: asyncio.Future[Any]) -> None:
        error = None if attempt.cancelled() else attempt.exception()
        if self.done():
            # Serving stopped while a client was being accepted.
            if not attempt.cancelled() and error is None:
                attempt.result()[0].close()
            return
        if attempt.cancelled():
            super().cancel()
        elif error is None:
            self.set_result(attempt.result())
        elif client_left(error) and self._listener.fileno() != -1:
            try:
                self._start()
            except OSError as failed:
                self.set_exception(failed)
        else:
            self.set_exception(error)

    def cancel(self, msg: Any | None = None) -> bool:
        if self._attempt is not None:
            self._attempt.cancel()
        return super().cancel(msg)


def loop_factory() -> Callable[[], asyncio.AbstractEventLoop] | None:
    """The loop the host runs on: Windows' own, with a patient listener."""
    if sys.platform == "win32":
        from asyncio.windows_events import IocpProactor

        class Proactor(IocpProactor):
            def accept(self, listener: socket.socket) -> asyncio.Future[Any]:
                accept = super().accept
                return PatientAccept(asyncio.get_running_loop(), listener, lambda: accept(listener))

        return lambda: asyncio.ProactorEventLoop(Proactor())
    return None
