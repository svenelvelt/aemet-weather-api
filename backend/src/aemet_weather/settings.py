"""The service's configuration, read from the environment (or a `.env` file when developing)."""

from datetime import date, timedelta
from typing import Final, Literal

from pydantic import BaseModel, Field, PositiveFloat, PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from aemet_weather.aemet.client import DEFAULT_BASE_URL
from aemet_weather.domain.chunks import FreshnessPolicy
from aemet_weather.domain.models import Station
from aemet_weather.service import LoadLimits


class StationEntry(BaseModel):
    """One station in the `STATIONS` catalogue.

    `data_from` is the earliest day AEMET has data for; months before it are
    never fetched.
    """

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    data_from: date


# The two meteorological stations the brief asks for. AEMET has no endpoint that
# lists them; its OpenAPI specification names them "Estación Meteorológica Juan
# Carlos I" and "Estación Meteorológica Gabriel de Castilla", shortened here since
# every station this service serves is meteorological. The first day of data was
# found by probing AEMET. The specification also lists the radiometric stations
# 89064R and 89064RA: probed, they report only radiation, none of the fields
# this service serves.
DEFAULT_STATIONS: Final = (
    StationEntry(id="89064", name="Juan Carlos I", data_from=date(1988, 1, 1)),
    StationEntry(id="89070", name="Gabriel de Castilla", data_from=date(2005, 1, 1)),
)


class Settings(BaseSettings):
    """Every setting, named after its environment variable (`AEMET_API_KEY` is `aemet_api_key`).

    The API key and the database URL (which holds a password) are secrets, so
    they never appear when the settings are printed or logged.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    aemet_api_key: SecretStr
    aemet_base_url: str = DEFAULT_BASE_URL
    database_url: SecretStr
    db_pool_size: PositiveInt = 5

    rate_limit_per_minute: PositiveInt = 15
    rate_limit_max_wait_seconds: PositiveFloat = 5

    recent_for_days: PositiveInt = 30
    refresh_recent_seconds: PositiveInt = 21_600
    refresh_old_empty_seconds: PositiveInt = 604_800
    empty_final_after_days: PositiveInt = 730

    max_range_days_raw: PositiveInt = 31
    max_range_days_aggregated: PositiveInt = 3653

    max_upstream_calls_per_request: PositiveInt = 10
    request_fetch_deadline_seconds: PositiveFloat = 20

    stations: tuple[StationEntry, ...] = DEFAULT_STATIONS

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # JSON lines for containers (log collectors parse them); text is easier to read locally.
    log_format: Literal["text", "json"] = "text"

    # Tracing; where spans go is set by the standard OTEL_EXPORTER_OTLP_* variables.
    otel_enabled: bool = False
    otel_service_name: str = "aemet-weather-api"

    @field_validator("stations")
    @classmethod
    def _check_station_catalogue(
        cls, stations: tuple[StationEntry, ...]
    ) -> tuple[StationEntry, ...]:
        """At least one station, each id once: requests look stations up by id."""
        if not stations:
            raise ValueError("needs at least one station")
        seen: set[str] = set()
        for station in stations:
            if station.id in seen:
                raise ValueError(f"lists station {station.id} more than once")
            seen.add(station.id)
        return stations

    def station_catalogue(self) -> tuple[Station, ...]:
        return tuple(Station(entry.id, entry.name, entry.data_from) for entry in self.stations)

    def freshness_policy(self) -> FreshnessPolicy:
        return FreshnessPolicy(
            recent_for=timedelta(days=self.recent_for_days),
            refresh_recent=timedelta(seconds=self.refresh_recent_seconds),
            refresh_old_empty=timedelta(seconds=self.refresh_old_empty_seconds),
            empty_final_after=timedelta(days=self.empty_final_after_days),
        )

    def load_limits(self) -> LoadLimits:
        return LoadLimits(
            calls_per_request=self.max_upstream_calls_per_request,
            deadline=timedelta(seconds=self.request_fetch_deadline_seconds),
        )
