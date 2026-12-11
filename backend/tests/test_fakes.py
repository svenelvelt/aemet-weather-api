from datetime import timedelta

import httpx
import pytest
from pydantic import SecretStr

from aemet_weather.aemet.client import AemetClient
from aemet_weather.aemet.errors import AemetUnavailableError
from aemet_weather.domain.ranges import TimeRange
from aemet_weather.ports import (
    CallSlot,
    FetchResult,
    NoCallSlotError,
    ObservationSource,
    ObservationStore,
    RateLimiter,
)
from tests.builders import observation, utc
from tests.fakes import FakeRateLimiter, FakeSource, InMemoryStore

pytestmark = pytest.mark.anyio

JANUARY = TimeRange(utc(2025, 1, 1), utc(2025, 2, 1))


async def test_the_implementations_match_the_ports() -> None:
    # Checked by mypy: each assignment fails type checking if a signature drifts.
    async with httpx.AsyncClient() as http:
        source: ObservationSource = AemetClient(http, SecretStr("key"))
    fake_source: ObservationSource = FakeSource()
    store: ObservationStore = InMemoryStore()
    limiter: RateLimiter = FakeRateLimiter()

    assert all((source, fake_source, store, limiter))


async def test_the_fake_source_answers_from_its_script() -> None:
    source = FakeSource()
    readings = [observation(JANUARY.start)]
    source.returns("89064", JANUARY.start, readings, remaining_calls=7)
    source.fails("89070", JANUARY.start, AemetUnavailableError("down"))

    scripted = await source.fetch("89064", JANUARY)
    unscripted = await source.fetch("89064", TimeRange(utc(2025, 2, 1), utc(2025, 3, 1)))
    with pytest.raises(AemetUnavailableError):
        await source.fetch("89070", JANUARY)

    assert scripted == FetchResult("JCI Estacion meteorologica", readings, remaining_calls=7)
    assert unscripted == FetchResult(None, [], remaining_calls=None)
    assert len(source.calls) == 3


async def test_the_fake_rate_limiter_refuses_after_its_allowance() -> None:
    limiter = FakeRateLimiter(allowed=1, retry_after=timedelta(seconds=12))

    slot = await limiter.acquire("89064", JANUARY.start)
    await limiter.record(slot, "data", timedelta(milliseconds=800))
    with pytest.raises(NoCallSlotError) as refused:
        await limiter.acquire("89064", JANUARY.start)

    assert slot == CallSlot(1)
    assert refused.value.retry_after == timedelta(seconds=12)
    assert limiter.recorded == [(slot, "data", timedelta(milliseconds=800))]
