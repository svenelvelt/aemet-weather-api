"""The requested period as a half-open interval of UTC instants."""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from aemet_weather.domain.models import Observation
from aemet_weather.domain.time_rules import require_utc


class InvalidRangeError(ValueError):
    """A requested period whose start is not before its end."""

    def __init__(self, start: datetime, end: datetime) -> None:
        super().__init__(f"start must be before end, got {start.isoformat()} to {end.isoformat()}")


@dataclass(frozen=True, slots=True)
class TimeRange:
    """The interval `[start, end)`: `start` is included, `end` is not.

    Half-open ranges can be laid end to end without gaps or overlaps, so a
    10-minute observation exactly at `end` belongs to the next range, never to
    both.
    """

    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        require_utc(self.start, "start")
        require_utc(self.end, "end")
        if self.start >= self.end:
            raise InvalidRangeError(self.start, self.end)

    def contains(self, instant: datetime) -> bool:
        return self.start <= instant < self.end

    def select(self, observations: Iterable[Observation]) -> list[Observation]:
        """Keep the observations inside the range, in their original order."""
        return [o for o in observations if self.contains(o.observed_at)]


def months(period: TimeRange) -> list[TimeRange]:
    """The UTC calendar months the period overlaps, oldest first.

    AEMET serves at most one month per call, and aligned months let different
    requests share what is already stored.
    """
    result = [month_of(period.start)]
    while result[-1].end < period.end:
        result.append(month_of(result[-1].end))
    return result


def month_of(instant: datetime) -> TimeRange:
    """The UTC calendar month containing `instant`."""
    start = datetime(instant.year, instant.month, 1, tzinfo=UTC)
    end = datetime(start.year + start.month // 12, start.month % 12 + 1, 1, tzinfo=UTC)
    return TimeRange(start, end)
