"""The one way work learns that a run was stopped, without asking the database.

A cancel is written by the API process into the run's own row. The process doing the work cannot see that row change
without reading it, and reading it once per second from inside a model call is a query per second per running call. So
the read happens where the work already touches the database on a timer, the worker's lease heartbeat, and the answer
arrives here: the heartbeat sets the signal, and the work waits on it.

A stage that holds a signal never queries. It awaits :meth:`StopSignal.wait` inside a call that can be long, and reads
:attr:`StopSignal.stopped` between steps, which is a memory read.

The signal is set from the heartbeat thread and awaited on the event loop of the call, so it carries both: a
``threading.Event`` for the flag any thread may read, and one ``asyncio.Event`` per waiter, set through the loop it
belongs to.

**The bound this puts on a cancel.** A signal is only as fresh as its writer. The worker passes its own, filled by the
lease heartbeat, so a real scan sees a cancel at the next heartbeat. A caller that passes none gets the fallback
watcher, which reads the row once per ``STOP_CHECK_SECONDS``, one second: such a caller sees a cancel up to one tick
late, and a check made between steps reads whatever the last tick wrote. Nothing here polls per call, and adding a read
inside a model call is the query per second this module exists to remove.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading


class StopSignal:
    """A stop asked for outside the work in hand: set by whoever watches the run, awaited by the work."""

    def __init__(self) -> None:
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._waiters: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []

    @property
    def stopped(self) -> bool:
        """Whether a stop has been asked for. A memory read: safe to call between steps, and inside a thread."""
        return self._stopped.is_set()

    def stop(self) -> None:
        """Ask the work to stop. Safe from any thread, and safe to call more than once."""
        self._stopped.set()
        with self._lock:
            waiters = list(self._waiters)
        for loop, event in waiters:
            # A loop that is already closed has no work left to wake, so that is not a failure to report.
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(event.set)

    def wait_stopped(self, timeout: float) -> bool:
        """Wait up to ``timeout`` seconds for a stop, and say whether one arrived.

        For a thread that has to re-read something on a timer: it waits here instead of sleeping, so a stop ends it at
        once instead of up to one interval late. A coroutine wants :meth:`wait`, which also hands the stop to the loop
        the work is running on.
        """
        return self._stopped.wait(timeout)

    async def wait(self) -> None:
        """Wait until a stop is asked for. Returns at once when one already was."""
        if self._stopped.is_set():
            return
        loop = asyncio.get_running_loop()
        event = asyncio.Event()
        with self._lock:
            self._waiters.append((loop, event))
        try:
            if self._stopped.is_set():  # a stop that landed between the check above and the registration
                return
            await event.wait()
        finally:
            with self._lock:
                self._waiters.remove((loop, event))
