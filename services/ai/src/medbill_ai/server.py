"""A time limit for receiving a request, which the server does not have on its own.

Without one, a client that never finishes its headers holds its connection for ever.
"""

from asyncio import TimerHandle, Transport

import h11
from uvicorn.protocols.http.h11_impl import H11Protocol

_RECEIVED = (h11.DONE, h11.MUST_CLOSE, h11.CLOSED)


class RequestDeadline(H11Protocol):
    """Closes a connection whose request has not fully arrived in time.

    The time starts when the connection opens, and on a kept connection with the
    next request's first bytes. Waiting between requests is limited by uvicorn's
    keep-alive timeout.
    """

    # Every request the service takes is tiny. Render's own proxy may or may not
    # absorb slow ones; this does not depend on it.
    deadline_seconds = 10.0
    _timer: TimerHandle | None = None

    def connection_made(self, transport: Transport) -> None:  # type: ignore[override]
        super().connection_made(transport)
        self._expect_request()

    def data_received(self, data: bytes) -> None:
        self._expect_request()
        super().data_received(data)
        if self.conn.their_state in _RECEIVED:
            self._stop_timer()

    def connection_lost(self, exc: Exception | None) -> None:
        self._stop_timer()
        super().connection_lost(exc)

    def _expect_request(self) -> None:
        if self._timer is None:
            # abort, not close: nothing is owed to a client that has not asked.
            self._timer = self.loop.call_later(self.deadline_seconds, self.transport.abort)

    def _stop_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
