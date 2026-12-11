import asyncio
import logging
from datetime import timedelta

import pytest

from aemet_weather.resilience.retry import RetryPolicy

pytestmark = pytest.mark.anyio


class TransientError(Exception):
    pass


class PermanentError(Exception):
    pass


def is_transient(error: Exception) -> bool:
    return isinstance(error, TransientError)


class RecordingSleep:
    def __init__(self) -> None:
        self.delays: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)


class Scripted:
    """An operation that raises the given errors in turn, then returns "ok"."""

    def __init__(self, *errors: BaseException) -> None:
        self.errors = list(errors)
        self.calls = 0

    async def __call__(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return "ok"


def policy(sleep: RecordingSleep, jitter: float = 1.0) -> RetryPolicy:
    return RetryPolicy(is_transient, sleep=sleep, jitter=lambda: jitter)


async def test_a_first_success_is_returned_without_waiting() -> None:
    sleep = RecordingSleep()
    operation = Scripted()

    assert await policy(sleep).run(operation) == "ok"
    assert operation.calls == 1
    assert sleep.delays == []


async def test_transient_failures_are_retried_with_doubling_delays() -> None:
    sleep = RecordingSleep()
    operation = Scripted(TransientError(), TransientError())

    assert await policy(sleep).run(operation) == "ok"
    assert operation.calls == 3
    assert sleep.delays == [1.0, 2.0]


async def test_each_delay_is_a_random_share_of_the_backoff() -> None:
    sleep = RecordingSleep()

    await policy(sleep, jitter=0.25).run(Scripted(TransientError(), TransientError()))

    assert sleep.delays == [0.25, 0.5]


async def test_delays_are_capped() -> None:
    sleep = RecordingSleep()
    retry = RetryPolicy(
        is_transient,
        attempts=4,
        base_delay=timedelta(seconds=3),
        max_delay=timedelta(seconds=5),
        sleep=sleep,
        jitter=lambda: 1.0,
    )

    await retry.run(Scripted(TransientError(), TransientError(), TransientError()))

    assert sleep.delays == [3.0, 5.0, 5.0]


async def test_the_last_error_is_raised_once_attempts_run_out() -> None:
    sleep = RecordingSleep()
    last = TransientError("third")
    operation = Scripted(TransientError("first"), TransientError("second"), last)

    with pytest.raises(TransientError) as raised:
        await policy(sleep).run(operation)

    assert raised.value is last
    assert operation.calls == 3
    assert len(sleep.delays) == 2


@pytest.mark.parametrize(
    "errors",
    [
        pytest.param([PermanentError()], id="on the first attempt"),
        pytest.param([TransientError(), PermanentError()], id="after a retry"),
    ],
)
async def test_a_permanent_error_is_raised_at_once(errors: list[Exception]) -> None:
    operation = Scripted(*errors)

    with pytest.raises(PermanentError):
        await policy(RecordingSleep()).run(operation)

    assert operation.calls == len(errors)


async def test_a_single_attempt_is_never_retried() -> None:
    sleep = RecordingSleep()
    operation = Scripted(TransientError())

    with pytest.raises(TransientError):
        await RetryPolicy(is_transient, attempts=1, sleep=sleep).run(operation)

    assert operation.calls == 1
    assert sleep.delays == []


async def test_cancellation_is_never_retried() -> None:
    operation = Scripted(asyncio.CancelledError())

    with pytest.raises(asyncio.CancelledError):
        await policy(RecordingSleep()).run(operation)

    assert operation.calls == 1


async def test_each_retry_is_logged_with_the_error_and_the_delay(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="aemet_weather.resilience.retry")

    await policy(RecordingSleep()).run(Scripted(TransientError()))

    assert [r.getMessage() for r in caplog.records] == [
        "attempt 1 of 3 failed with TransientError; retrying in 1.00 s"
    ]
    assert caplog.records[0].levelno == logging.WARNING


@pytest.mark.parametrize("attempts", [0, -1])
def test_at_least_one_attempt_is_required(attempts: int) -> None:
    with pytest.raises(ValueError, match="attempts"):
        RetryPolicy(is_transient, attempts=attempts)
