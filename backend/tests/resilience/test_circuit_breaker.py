import asyncio
import logging
from datetime import timedelta

import pytest

from aemet_weather.resilience.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
)

pytestmark = pytest.mark.anyio

RESET_AFTER = timedelta(seconds=60)


class OutageError(Exception):
    pass


class UnusableAnswerError(Exception):
    pass


def is_outage(error: Exception) -> bool:
    return isinstance(error, OutageError)


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, by: timedelta) -> None:
        self.now += by.total_seconds()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def breaker(clock: FakeClock) -> CircuitBreaker:
    return CircuitBreaker(is_outage, clock=clock)


async def succeed() -> str:
    return "ok"


async def fail() -> str:
    raise OutageError


async def fail_unusable() -> str:
    raise UnusableAnswerError


def state_of(breaker: CircuitBreaker) -> CircuitState:
    # A function call, so mypy doesn't narrow the state between two checks.
    return breaker.state


async def fail_times(breaker: CircuitBreaker, times: int) -> None:
    for _ in range(times):
        with pytest.raises(OutageError):
            await breaker.call(fail)


async def test_a_closed_circuit_passes_calls_through(breaker: CircuitBreaker) -> None:
    assert await breaker.call(succeed) == "ok"
    assert state_of(breaker) is CircuitState.CLOSED


async def test_it_opens_after_5_consecutive_failures(breaker: CircuitBreaker) -> None:
    await fail_times(breaker, 4)
    assert state_of(breaker) is CircuitState.CLOSED

    await fail_times(breaker, 1)
    assert state_of(breaker) is CircuitState.OPEN


async def test_an_open_circuit_fails_fast_without_calling(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(timedelta(seconds=15))
    calls = 0

    async def counted() -> str:
        nonlocal calls
        calls += 1
        return "ok"

    with pytest.raises(CircuitOpenError) as raised:
        await breaker.call(counted)

    assert calls == 0
    assert raised.value.retry_after == timedelta(seconds=45)


async def test_a_success_resets_the_failure_count(breaker: CircuitBreaker) -> None:
    await fail_times(breaker, 4)
    await breaker.call(succeed)
    await fail_times(breaker, 4)

    assert state_of(breaker) is CircuitState.CLOSED


async def test_an_error_that_is_not_an_outage_passes_through_and_changes_nothing(
    breaker: CircuitBreaker,
) -> None:
    await fail_times(breaker, 4)
    with pytest.raises(UnusableAnswerError):
        await breaker.call(fail_unusable)
    assert state_of(breaker) is CircuitState.CLOSED

    await fail_times(breaker, 1)
    assert state_of(breaker) is CircuitState.OPEN


async def test_it_lets_one_trial_call_through_after_60_seconds(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER - timedelta(seconds=1))
    assert state_of(breaker) is CircuitState.OPEN

    clock.advance(timedelta(seconds=1))
    assert state_of(breaker) is CircuitState.HALF_OPEN


async def test_a_successful_trial_closes_the_circuit(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)

    assert await breaker.call(succeed) == "ok"
    assert state_of(breaker) is CircuitState.CLOSED
    await fail_times(breaker, 4)
    assert state_of(breaker) is CircuitState.CLOSED


async def test_a_failed_trial_opens_the_circuit_for_another_60_seconds(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)

    await fail_times(breaker, 1)

    assert state_of(breaker) is CircuitState.OPEN
    with pytest.raises(CircuitOpenError) as raised:
        await breaker.call(succeed)
    assert raised.value.retry_after == RESET_AFTER


async def test_a_trial_that_is_not_an_outage_lets_the_next_caller_try(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)

    with pytest.raises(UnusableAnswerError):
        await breaker.call(fail_unusable)

    assert state_of(breaker) is CircuitState.HALF_OPEN
    assert await breaker.call(succeed) == "ok"
    assert state_of(breaker) is CircuitState.CLOSED


async def test_other_callers_fail_fast_while_the_trial_runs(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)
    release = asyncio.Event()

    async def slow_success() -> str:
        await release.wait()
        return "ok"

    trial = asyncio.create_task(breaker.call(slow_success))
    await asyncio.sleep(0)

    with pytest.raises(CircuitOpenError) as raised:
        await breaker.call(succeed)
    assert raised.value.retry_after == timedelta(seconds=1)

    release.set()
    assert await trial == "ok"
    assert state_of(breaker) is CircuitState.CLOSED


async def test_a_cancelled_trial_lets_the_next_caller_try(
    breaker: CircuitBreaker, clock: FakeClock
) -> None:
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)
    never = asyncio.Event()

    async def hang() -> str:
        await never.wait()
        return "never"

    trial = asyncio.create_task(breaker.call(hang))
    await asyncio.sleep(0)
    trial.cancel()
    with pytest.raises(asyncio.CancelledError):
        await trial

    assert state_of(breaker) is CircuitState.HALF_OPEN
    assert await breaker.call(succeed) == "ok"


async def test_a_late_failure_of_a_call_started_before_opening_does_not_restart_the_wait(
    breaker: CircuitBreaker, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="aemet_weather.resilience.circuit_breaker")
    release = asyncio.Event()

    async def slow_failure() -> str:
        await release.wait()
        raise OutageError

    in_flight = asyncio.create_task(breaker.call(slow_failure))
    await asyncio.sleep(0)
    await fail_times(breaker, 5)
    clock.advance(timedelta(seconds=30))

    release.set()
    with pytest.raises(OutageError):
        await in_flight
    clock.advance(timedelta(seconds=30))

    assert state_of(breaker) is CircuitState.HALF_OPEN
    assert len(caplog.records) == 1


async def test_a_failed_trial_is_logged(
    breaker: CircuitBreaker, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.WARNING, logger="aemet_weather.resilience.circuit_breaker")
    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)
    caplog.clear()

    await fail_times(breaker, 1)

    assert [r.getMessage() for r in caplog.records] == [
        "circuit opened again: the trial call failed; next trial call in 60 s"
    ]


async def test_state_changes_are_logged(
    breaker: CircuitBreaker, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="aemet_weather.resilience.circuit_breaker")

    await fail_times(breaker, 5)
    clock.advance(RESET_AFTER)
    await breaker.call(succeed)

    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (logging.WARNING, "circuit opened after 5 consecutive failures; next trial call in 60 s"),
        (logging.INFO, "circuit half-open: trying one call"),
        (logging.INFO, "circuit closed"),
    ]


def test_the_state_values_are_readable_words() -> None:
    assert [s.value for s in CircuitState] == ["closed", "open", "half_open"]


@pytest.mark.parametrize("threshold", [0, -1])
def test_at_least_one_failure_is_required_to_open(threshold: int) -> None:
    with pytest.raises(ValueError, match="failure_threshold"):
        CircuitBreaker(is_outage, failure_threshold=threshold)
