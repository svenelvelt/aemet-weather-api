"""Small helpers shared by the tests: domain values and recorded AEMET responses."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from aemet_weather.domain.models import Field, Observation

AEMET_FIXTURES = Path(__file__).parent / "fixtures" / "aemet"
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


def aemet_fixture(name: str) -> bytes:
    """The raw bytes of a recorded AEMET response, as received."""
    return (AEMET_FIXTURES / name).read_bytes()
