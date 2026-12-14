"""How request times are read and how instants are shown in Europe/Madrid time."""

import re
from datetime import UTC, datetime, timedelta
from typing import Final
from zoneinfo import ZoneInfo

MADRID: Final = ZoneInfo("Europe/Madrid")

# The brief's format plus an optional offset. fromisoformat alone is far more
# lenient: it also takes date-only values (read as midnight), partial times,
# week dates, the compact form and offsets without a colon. So the pattern fixes
# the shape and fromisoformat checks the values. [0-9] rather than \d, which also
# matches non-ASCII digits, so the pattern alone states what is accepted. The hour
# is limited to 00-23 here because Python 3.14's fromisoformat reads 24:00:00 as
# the next midnight, while 3.13 rejects it; the API must not depend on the version.
_DATETIME_PATTERN: Final = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-9]{2}:[0-9]{2}"
    r"(?:Z|[+-][0-9]{2}:[0-9]{2})?"
)
_EXPECTED_FORMAT: Final = "YYYY-MM-DDTHH:MM:SS, optionally followed by Z or ±HH:MM"


class InvalidDatetimeError(ValueError):
    """A request time that does not follow the documented format."""

    def __init__(self, text: str) -> None:
        super().__init__(f"invalid datetime {text!r}: expected {_EXPECTED_FORMAT}")


def parse_instant(text: str) -> datetime:
    """Parse a request time into a UTC instant.

    A value with an offset is honoured. A value without one is Europe/Madrid
    local time, resolved with zoneinfo's default `fold=0`:

    - a repeated time (the hour clocks go back) is the first occurrence;
    - a skipped time (the hour clocks go forward) is read with the offset in
      force before the change, so 02:30 on that day becomes 03:30+02:00.
    """
    if not _DATETIME_PATTERN.fullmatch(text):
        raise InvalidDatetimeError(text)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as error:  # impossible dates and offsets beyond ±24h
        raise InvalidDatetimeError(text) from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=MADRID)
    return parsed.astimezone(UTC)


def require_utc(value: datetime, name: str) -> None:
    """Reject a time that is naive or not in UTC.

    Internally every instant is UTC; local time is applied only when reading
    request times and when bucketing and formatting output.
    """
    offset = value.utcoffset()
    if offset is None:
        raise ValueError(f"{name} needs a time zone, got {value.isoformat()}")
    if offset != timedelta(0):
        raise ValueError(f"{name} must be in UTC, got {value.isoformat()}")


def to_local(instant: datetime) -> datetime:
    """Show an instant in Europe/Madrid time, with the offset in force then."""
    if instant.tzinfo is None:
        raise ValueError(f"instant needs a time zone, got {instant.isoformat()}")
    return instant.astimezone(MADRID)


def wall_clock_between(start: datetime, end: datetime) -> timedelta:
    """The time from `start` to `end` as Madrid's clocks show it.

    Calendar days count 24 hours even on the days clocks change, so a Madrid
    October is 31 days, though it lasts 31 days and an hour.
    """
    start_on_clock = to_local(start).replace(tzinfo=None)
    end_on_clock = to_local(end).replace(tzinfo=None)
    return end_on_clock - start_on_clock
