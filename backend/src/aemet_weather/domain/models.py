"""Core value types shared by every layer."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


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

    `observed_at` must be in UTC. Local time is applied only when bucketing and
    formatting output, so a naive or local time here is always a bug upstream.
    """

    station_id: str
    observed_at: datetime
    temperature: float | None
    pressure: float | None
    wind_speed: float | None

    def __post_init__(self) -> None:
        if not self.station_id:
            msg = "station_id must not be empty"
            raise ValueError(msg)
        offset = self.observed_at.utcoffset()
        if offset is None:
            msg = f"observed_at needs a time zone, got {self.observed_at.isoformat()}"
            raise ValueError(msg)
        if offset != timedelta(0):
            msg = f"observed_at must be in UTC, got {self.observed_at.isoformat()}"
            raise ValueError(msg)


def resolve_fields(requested: Iterable[Field]) -> tuple[Field, ...]:
    """Return the fields to output: all of them if none were requested.

    Duplicates are dropped and the caller's order is kept.
    """
    fields = tuple(dict.fromkeys(requested))
    return fields or tuple(Field)
