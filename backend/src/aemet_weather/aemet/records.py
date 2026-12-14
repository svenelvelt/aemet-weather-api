"""Turning AEMET's raw Antarctic records into observations."""

import json
import logging
import math
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Final

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    FiniteFloat,
    TypeAdapter,
    ValidationError,
)

from aemet_weather.aemet.errors import AemetInvalidResponseError
from aemet_weather.domain.models import Observation

logger = logging.getLogger(__name__)

ENCODING: Final = "iso-8859-15"  # declared by AEMET for its data downloads


def _missing_to_none(value: object) -> object:
    # AEMET marks a missing reading with the string "NaN". A bare NaN token (which
    # Python's json module accepts), null or an absent field mean the same.
    if value is None or value == "NaN" or (isinstance(value, float) and math.isnan(value)):
        return None
    return value


type Reading = Annotated[FiniteFloat | None, BeforeValidator(_missing_to_none)]


class _Record(BaseModel):
    """The fields of one raw record that we use; the rest are ignored.

    Names mirror AEMET's JSON, so they can be checked against its docs:

    - `identificacion`: station id, e.g. "89064"
    - `nombre`: station name, e.g. "JCI Estacion meteorologica"
    - `fhora`: observation time, in UTC
    - `temp`: air temperature in °C
    - `pres`: air pressure in hPa
    - `vel`: wind speed in m/s
    """

    model_config = ConfigDict(extra="ignore", frozen=True)

    identificacion: str
    nombre: str
    fhora: AwareDatetime
    temp: Reading = None
    pres: Reading = None
    vel: Reading = None


_RECORDS: Final = TypeAdapter(list[_Record])


def read_json(payload: bytes) -> object:
    """Decode an AEMET body as declared (ISO-8859-15) and parse it as JSON."""
    try:
        return json.loads(payload.decode(ENCODING))
    except ValueError as error:  # JSONDecodeError is a ValueError
        raise AemetInvalidResponseError(
            f"AEMET answered with something that is not JSON: {error}"
        ) from error


def parse_records(raw: object, station_id: str) -> tuple[str | None, list[Observation]]:
    """Turn a parsed `datos` download for `station_id` into observations in UTC.

    Returns the station's name as AEMET gives it (`nombre`; None when there are
    no records) and the observations, one per instant.

    Raises AemetInvalidResponseError for anything that is not a list of records
    for that station.
    """
    try:
        records = _RECORDS.validate_python(raw)
    except ValidationError as error:
        raise AemetInvalidResponseError(
            f"unreadable AEMET data for station {station_id}: {error}"
        ) from error

    foreign = {r.identificacion for r in records} - {station_id}
    if foreign:
        raise AemetInvalidResponseError(
            f"AEMET data for station {station_id} contains stations {sorted(foreign)}"
        )

    station_name = records[0].nombre if records else None
    observations = [
        Observation(
            station_id=station_id,
            observed_at=r.fhora.astimezone(UTC),
            temperature=r.temp,
            pressure=r.pres,
            wind_speed=r.vel,
        )
        for r in records
    ]
    return station_name, _first_per_instant(observations, station_id)


def _first_per_instant(observations: Sequence[Observation], station_id: str) -> list[Observation]:
    """Keep the first reading of each instant and log any repeats.

    A repeat would break the store's primary key and fail the whole month;
    one reading dropped from thousands barely moves an average.
    """
    by_instant: dict[datetime, Observation] = {}
    for observation in observations:
        by_instant.setdefault(observation.observed_at, observation)

    repeats = len(observations) - len(by_instant)
    if repeats:
        logger.warning(
            "AEMET sent %d repeated readings for station %s; kept the first of each",
            repeats,
            station_id,
        )
    return list(by_instant.values())
