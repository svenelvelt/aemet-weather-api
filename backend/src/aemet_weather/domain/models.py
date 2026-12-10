"""Core value types shared by every layer."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from aemet_weather.domain.time_rules import require_utc


class Field(StrEnum):
    """A measured quantity a caller can ask for. Values are the API words."""

    TEMPERATURE = "temperature"
    PRESSURE = "pressure"
    WIND_SPEED = "wind_speed"


class Aggregation(StrEnum):
    """How observations are grouped into buckets of Europe/Madrid local time."""

    NONE = "none"
    HOURLY = "hourly"
    DAILY = "daily"
    MONTHLY = "monthly"


@dataclass(frozen=True, slots=True)
class Station:
    """An entry in the configured station catalogue."""

    id: str
    name: str


@dataclass(frozen=True, slots=True)
class Observation:
    """One 10-minute measurement of a station.

    `observed_at` must be in UTC; a naive or local time here is a bug upstream.
    """

    station_id: str
    observed_at: datetime
    temperature: float | None
    pressure: float | None
    wind_speed: float | None

    def __post_init__(self) -> None:
        if not self.station_id:
            raise ValueError("station_id must not be empty")
        require_utc(self.observed_at, "observed_at")


def resolve_fields(requested: Iterable[Field]) -> tuple[Field, ...]:
    """Return the fields to output: all of them if none were requested.

    Duplicates are dropped and the caller's order is kept.
    """
    fields = tuple(dict.fromkeys(requested))
    return fields or tuple(Field)
