"""Sharing one running call between concurrent callers asking for the same thing."""

import asyncio
import logging
from collections.abc import Callable, Coroutine, Hashable
from typing import Any, Final

logger: Final = logging.getLogger(__name__)


class SingleFlight[K: Hashable, V]:
    """Runs at most one call per key at a time; concurrent callers share it.

    The first caller for a key starts the call as a task, and callers arriving
    while it runs await the same task, so ten requests for one month cost one
    fetch. Every caller gets the same result or the same error. Nothing is
    kept once the call finishes: the next caller starts a new one.

    Cancelling a caller doesn't cancel the shared call, since others may be
    waiting for it. If every caller leaves, the call still finishes, so the
    work isn't lost (a fetched month still gets saved).

    Meant for one asyncio event loop: it only coordinates callers in this
    process.
    """

    def __init__(self) -> None:
        self._running: dict[K, asyncio.Task[V]] = {}

    async def run(self, key: K, operation: Callable[[], Coroutine[Any, Any, V]]) -> V:
        task = self._running.get(key)
        if task is None:
            task = asyncio.create_task(operation(), name=f"single-flight {key}")
            self._running[key] = task
            task.add_done_callback(lambda done: self._finished(key, done))
        else:
            logger.info("joining the call already running for %s", key)
        # Waiting with asyncio.wait means cancelling this caller stops only its
        # wait, never the shared task (like asyncio.shield, but without Python
        # 3.14 reporting the task's later failure as unhandled).
        await asyncio.wait([task])
        return task.result()

    def _finished(self, key: K, task: asyncio.Task[V]) -> None:
        del self._running[key]
        # Calling exception() marks a failure as retrieved, so asyncio doesn't log
        # it as unhandled when every caller has left. A cancelled task has none
        # and would raise here.
        if not task.cancelled():
            task.exception()
