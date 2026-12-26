"""Parse FRED observation responses into typed, provenance-carrying records.

FRED returns every value as a string. A single dot "." means "no
observation" (e.g. a market holiday). We turn it into None, never zero.
"""

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

MISSING_MARKER = "."


class FredParseError(ValueError):
    """The response is not a FRED observations payload we understand."""


@dataclass(frozen=True)
class BenchmarkObservation:
    """One dated value of a FRED rate series, with where and when it came from."""

    series_id: str
    observation_date: date
    # Percent per year: 4.25 means 4.25%. None = FRED published "." (no value).
    value_percent: Decimal | None
    # FRED "real-time period": the dates between which this value was the
    # published one. A vintage starting after a backtest cutoff is hindsight.
    vintage_start: date
    vintage_end: date
    retrieved_at: datetime | None
    source_url: str
    # True only for hand-entered teaching values. Never shown as FRED data.
    is_illustrative: bool = False


def parse_observations(
    content: bytes, series_id: str, retrieved_at: datetime, source_url: str
) -> list[BenchmarkObservation]:
    try:
        payload = json.loads(content)
        rows = payload["observations"]
    except (ValueError, KeyError, TypeError) as exc:
        raise FredParseError(f"not a FRED observations payload for {series_id}") from exc

    observations: list[BenchmarkObservation] = []
    for row in rows:
        try:
            raw_value = str(row["value"]).strip()
            value = None if raw_value == MISSING_MARKER else Decimal(raw_value)
            observations.append(
                BenchmarkObservation(
                    series_id=series_id,
                    observation_date=date.fromisoformat(row["date"]),
                    value_percent=value,
                    vintage_start=date.fromisoformat(row["realtime_start"]),
                    vintage_end=date.fromisoformat(row["realtime_end"]),
                    retrieved_at=retrieved_at,
                    source_url=source_url,
                )
            )
        except (KeyError, ValueError, InvalidOperation) as exc:
            raise FredParseError(f"unreadable observation in {series_id}: {row!r}") from exc
    return observations


def illustrative_observation(
    series_id: str, observation_date: date, value_percent: Decimal
) -> BenchmarkObservation:
    """A hand-entered value for examples and tests, clearly marked as such."""
    return BenchmarkObservation(
        series_id=series_id,
        observation_date=observation_date,
        value_percent=value_percent,
        vintage_start=observation_date,
        vintage_end=observation_date,
        retrieved_at=None,
        source_url="ILLUSTRATIVE: hand-entered, not retrieved from FRED",
        is_illustrative=True,
    )
