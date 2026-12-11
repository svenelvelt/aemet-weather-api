import asyncio
import gc
import logging
from typing import Any

import pytest

from aemet_weather.resilience.single_flight import SingleFlight

pytestmark = pytest.mark.anyio


class FetchError(Exception):
    pass


class Gated:
    """An operation that waits until released, counting how often it started."""

    def __init__(self, result: str = "ok", error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls = 0
        self.finished = 0
        self.release = asyncio.Event()

    async def __call__(self) -> str:
        self.calls += 1
        await self.release.wait()
        self.finished += 1
        if self.error is not None:
            raise self.error
        return self.result


async def settle() -> None:
    """Let every ready task run until it blocks."""
    for _ in range(5):
        await asyncio.sleep(0)


async def test_concurrent_callers_for_one_key_share_one_call() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()

    callers = [asyncio.create_task(flight.run("89064/2025-01", operation)) for _ in range(10)]
    await settle()
    operation.release.set()

    assert await asyncio.gather(*callers) == ["ok"] * 10
    assert operation.calls == 1


async def test_different_keys_run_separately() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    january, february = Gated("jan"), Gated("feb")

    first = asyncio.create_task(flight.run("2025-01", january))
    second = asyncio.create_task(flight.run("2025-02", february))
    await settle()
    january.release.set()
    february.release.set()

    assert (await first, await second) == ("jan", "feb")
    assert (january.calls, february.calls) == (1, 1)


async def test_a_failure_reaches_every_caller() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    error = FetchError()
    operation = Gated(error=error)

    callers = [asyncio.create_task(flight.run("key", operation)) for _ in range(3)]
    await settle()
    operation.release.set()
    results = await asyncio.gather(*callers, return_exceptions=True)

    assert results == [error, error, error]
    assert operation.calls == 1


async def test_a_finished_call_is_not_cached() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()
    operation.release.set()

    await flight.run("key", operation)
    await flight.run("key", operation)

    assert operation.calls == 2


async def test_a_call_after_a_failure_starts_afresh() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    failing = Gated(error=FetchError())
    failing.release.set()
    with pytest.raises(FetchError):
        await flight.run("key", failing)

    working = Gated()
    working.release.set()

    assert await flight.run("key", working) == "ok"


async def test_cancelling_one_caller_leaves_the_others_and_the_call_running() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()

    leaving = asyncio.create_task(flight.run("key", operation))
    staying = asyncio.create_task(flight.run("key", operation))
    await settle()
    leaving.cancel()
    await settle()
    operation.release.set()

    assert await staying == "ok"
    assert leaving.cancelled()
    assert operation.finished == 1


async def test_the_call_finishes_even_when_every_caller_left() -> None:
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()

    caller = asyncio.create_task(flight.run("key", operation))
    await settle()
    caller.cancel()
    await settle()
    operation.release.set()
    await settle()

    assert operation.finished == 1


async def test_cancelling_the_shared_call_reaches_every_caller_and_frees_the_key() -> None:
    reported: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(
        lambda _loop, context: reported.append(context)
    )
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()

    callers = [asyncio.create_task(flight.run("key", operation)) for _ in range(2)]
    await settle()
    (shared,) = (t for t in asyncio.all_tasks() if t.get_name() == "single-flight key")
    shared.cancel()
    results = await asyncio.gather(*callers, return_exceptions=True)

    assert all(isinstance(r, asyncio.CancelledError) for r in results)
    assert reported == []
    again = Gated()
    again.release.set()
    assert await flight.run("key", again) == "ok"


async def test_a_failure_nobody_waits_for_is_not_reported_as_unhandled() -> None:
    reported: list[dict[str, Any]] = []
    asyncio.get_running_loop().set_exception_handler(
        lambda _loop, context: reported.append(context)
    )
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated(error=FetchError())

    caller = asyncio.create_task(flight.run("key", operation))
    await settle()
    caller.cancel()
    await settle()
    operation.release.set()
    await settle()
    del caller  # its traceback would keep the shared task alive past gc
    gc.collect()

    assert operation.finished == 1
    assert reported == []


async def test_joining_a_running_call_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="aemet_weather.resilience.single_flight")
    flight: SingleFlight[str, str] = SingleFlight()
    operation = Gated()

    callers = [asyncio.create_task(flight.run("89064/2025-01", operation)) for _ in range(2)]
    await settle()
    operation.release.set()
    await asyncio.gather(*callers)

    assert [r.getMessage() for r in caplog.records] == [
        "joining the call already running for 89064/2025-01"
    ]
