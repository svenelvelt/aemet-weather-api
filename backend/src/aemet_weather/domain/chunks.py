"""Stored months of a station and when to ask AEMET for them again."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from typing import assert_never

from aemet_weather.domain.models import Observation
from aemet_weather.domain.ranges import TimeRange, month_of
from aemet_weather.domain.time_rules import require_utc


class ChunkStatus(StrEnum):
    """What AEMET answered for a month, derived from the chunk's row count.

    Values are the words the audit log records as a call's outcome.
    """

    DATA = "data"
    EMPTY = "empty"


@dataclass(frozen=True, slots=True)
class Chunk:
    """The record of one fetched month of one station.

    Its existence tells "AEMET has nothing for this month" (`empty`) apart from
    "never asked" (no chunk). `station_name` is the name AEMET sent, if any.
    """

    station_id: str
    month_start: datetime
    row_count: int
    fetched_at: datetime
    station_name: str | None = None

    def __post_init__(self) -> None:
        require_utc(self.month_start, "month_start")
        require_utc(self.fetched_at, "fetched_at")
        if self.month_start != month_of(self.month_start).start:
            raise ValueError(
                f"month_start must be the first instant of a UTC month, got {self.month_start}"
            )
        if self.row_count < 0:
            raise ValueError(f"row_count must not be negative, got {self.row_count}")

    @property
    def status(self) -> ChunkStatus:
        return ChunkStatus.DATA if self.row_count else ChunkStatus.EMPTY

    def check_matches(self, observations: Sequence[Observation]) -> None:
        """Check that `observations` are exactly the readings this chunk describes.

        That is: its station, its month, and `row_count` of them. Saving a month
        replaces it, so a reading outside it would never be replaced, and
        `row_count` decides whether the month counts as having data.
        """
        month = month_of(self.month_start)
        for observation in observations:
            if observation.station_id != self.station_id:
                raise ValueError(
                    f"a reading of station {observation.station_id} in a chunk of {self.station_id}"
                )
            if not month.contains(observation.observed_at):
                raise ValueError(
                    f"a reading at {observation.observed_at.isoformat()} is outside the month "
                    f"of {self.month_start.isoformat()}"
                )
        if len(observations) != self.row_count:
            raise ValueError(f"row_count is {self.row_count}, got {len(observations)} readings")


def may_have_data(month: TimeRange, *, data_from: date, now: datetime) -> bool:
    """Whether the source can have readings for `month` at all.

    Not if it hasn't begun yet, nor if it ends before the station's first data.
    """
    require_utc(now, "now")
    return month.start <= now and month.end > datetime.combine(data_from, time(), UTC)


@dataclass(frozen=True, slots=True)
class FreshnessPolicy:
    """Decides whether a month must be fetched from AEMET.

    A month is recent until it ended more than `recent_for` ago.

    - In the future, or before the station's first data: never fetched.
    - Never stored: fetched.
    - Recent, data or empty: fetched again after `refresh_recent`, since AEMET
      may still be adding to it.
    - Data, not recent, but fetched while it was: fetched once more, since
      AEMET may have added readings after that fetch.
    - Data, fetched after it stopped being recent: never fetched again
      (published data doesn't change).
    - Empty, not recent: fetched again after `refresh_old_empty`. AEMET
      publishes a year at a time, so the month may still await publication.
    - Empty, ended over `empty_final_after` ago: never fetched again. Its year
      is certainly published, so the month is a real gap.
    """

    recent_for: timedelta = timedelta(days=30)
    refresh_recent: timedelta = timedelta(hours=6)
    refresh_old_empty: timedelta = timedelta(days=7)
    empty_final_after: timedelta = timedelta(days=730)

    def should_fetch(
        self, month: TimeRange, chunk: Chunk | None, *, data_from: date, now: datetime
    ) -> bool:
        """Whether `month` is due for a fetch; `chunk` is its stored record, if any."""
        if not may_have_data(month, data_from=data_from, now=now):
            return False
        if chunk is None:
            return True
        if chunk.month_start != month.start:
            raise ValueError(f"chunk is for the month of {chunk.month_start}, not {month.start}")

        return self._due_again(month, chunk, now=now)

    def _due_again(self, month: TimeRange, chunk: Chunk, *, now: datetime) -> bool:
        """Whether a stored month is due for another fetch, by its age and status."""
        age = now - chunk.fetched_at
        ended_ago = now - month.end
        if ended_ago <= self.recent_for:
            return age >= self.refresh_recent
        match chunk.status:
            case ChunkStatus.DATA:
                return self._fetched_while_recent(month, chunk)
            case ChunkStatus.EMPTY:
                return ended_ago <= self.empty_final_after and age >= self.refresh_old_empty
            case _:
                assert_never(chunk.status)

    def _fetched_while_recent(self, month: TimeRange, chunk: Chunk) -> bool:
        """Whether the month was still recent when fetched, so it may lack later readings."""
        return chunk.fetched_at - month.end <= self.recent_for
