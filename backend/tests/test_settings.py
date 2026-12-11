from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from aemet_weather.domain.models import Station
from aemet_weather.settings import Settings

REQUIRED = {"AEMET_API_KEY": "secret-key", "DATABASE_URL": "postgresql+asyncpg://u:pw@db/weather"}


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test from an environment with no settings in it."""
    for name in (*REQUIRED, "STATIONS", "RATE_LIMIT_PER_MINUTE", "DB_POOL_SIZE"):
        monkeypatch.delenv(name, raising=False)


def settings_from(monkeypatch: pytest.MonkeyPatch, **environment: str) -> Settings:
    for name, value in {**REQUIRED, **environment}.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


@pytest.mark.parametrize("missing", ["AEMET_API_KEY", "DATABASE_URL"])
def test_the_key_and_the_database_url_are_required(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    for name, value in REQUIRED.items():
        if name != missing:
            monkeypatch.setenv(name, value)

    with pytest.raises(ValidationError, match=missing.lower()):
        Settings(_env_file=None)


def test_secrets_never_show_in_the_settings_text(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_from(monkeypatch)

    shown = f"{settings} {settings!r}"

    assert "secret-key" not in shown
    assert "pw@" not in shown


def test_the_defaults_follow_the_spec(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_from(monkeypatch)

    assert settings.aemet_base_url == "https://opendata.aemet.es/opendata"
    assert settings.db_pool_size == 5
    assert (settings.rate_limit_per_minute, settings.rate_limit_max_wait_seconds) == (15, 5)
    assert settings.max_upstream_calls_per_request == 10
    assert settings.request_fetch_deadline_seconds == 20
    assert settings.station_catalogue() == (
        Station("89064", "Juan Carlos I", date(1988, 1, 1)),
        Station("89070", "Gabriel de Castilla", date(2005, 1, 1)),
    )


def test_numbers_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = settings_from(monkeypatch, RATE_LIMIT_PER_MINUTE="12", DB_POOL_SIZE="8")

    assert (settings.rate_limit_per_minute, settings.db_pool_size) == (12, 8)


@pytest.mark.parametrize("value", ["0", "-1", "many"])
def test_a_count_that_is_not_positive_is_refused(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    with pytest.raises(ValidationError, match="rate_limit_per_minute"):
        settings_from(monkeypatch, RATE_LIMIT_PER_MINUTE=value)


def test_the_station_catalogue_is_read_as_json(monkeypatch: pytest.MonkeyPatch) -> None:
    stations = '[{"id": "89064R", "name": "JCI radiometric", "data_from": "2010-01-01"}]'

    settings = settings_from(monkeypatch, STATIONS=stations)

    assert settings.station_catalogue() == (Station("89064R", "JCI radiometric", date(2010, 1, 1)),)


@pytest.mark.parametrize(
    ("stations", "message"),
    [
        pytest.param("[]", "at least one station", id="empty"),
        pytest.param(
            '[{"id": "89064", "name": "A", "data_from": "1988-01-01"},'
            ' {"id": "89064", "name": "B", "data_from": "1988-01-01"}]',
            "89064 more than once",
            id="duplicate id",
        ),
    ],
)
def test_a_station_catalogue_that_cannot_work_is_refused(
    monkeypatch: pytest.MonkeyPatch, stations: str, message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        settings_from(monkeypatch, STATIONS=stations)


def test_the_freshness_and_load_settings_become_the_services_policies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = settings_from(monkeypatch)

    freshness = settings.freshness_policy()
    limits = settings.load_limits()

    assert freshness.refresh_recent == timedelta(hours=6)
    assert freshness.empty_final_after == timedelta(days=730)
    assert limits.calls_per_request == 10
    assert limits.deadline == timedelta(seconds=20)
