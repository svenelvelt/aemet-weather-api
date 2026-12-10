"""Small helpers for building domain values in tests."""

from datetime import UTC, datetime, timedelta

from aemet_weather.domain.models import Field, Observation

TEN_MINUTES = timedelta(minutes=10)
ALL_FIELDS = tuple(Field)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


def observation(
    observed_at: datetime,
    temperature: float | None = None,
    pressure: float | None = None,
    wind_speed: float | None = None,
) -> Observation:
    return Observation("89064", observed_at, temperature, pressure, wind_speed)
