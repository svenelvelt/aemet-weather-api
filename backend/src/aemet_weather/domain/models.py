"""Core value types shared by every layer."""

import math
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import assert_never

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
    """An entry in the configured station catalogue.

    `data_from` is the earliest day AEMET has data for: months before it are
    never fetched, so a range like 1900-2000 doesn't cost a call per month.
    """

    id: str
    name: str
    data_from: date


@dataclass(frozen=True, slots=True)
class Observation:
    """One 10-minute measurement of a station.

    `observed_at` must be in UTC, and a missing reading is `None`, never NaN.
    Anything else here is a bug upstream (NaN would also not be valid JSON).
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
        for field in Field:
            reading = self.value(field)
            if reading is not None and not math.isfinite(reading):
                raise ValueError(f"{field} must be a finite number or None, got {reading}")

    def value(self, field: Field) -> float | None:
        match field:
            case Field.TEMPERATURE:
                return self.temperature
            case Field.PRESSURE:
                return self.pressure
            case Field.WIND_SPEED:
                return self.wind_speed
            case _:
                assert_never(field)


def resolve_fields(requested: Iterable[Field]) -> tuple[Field, ...]:
    """Return the fields to output: all of them if none were requested.

    Duplicates are dropped and the caller's order is kept.
    """
    fields = tuple(dict.fromkeys(requested))
    return fields or tuple(Field)
