"""Fetch (cached) FRED observations and select the benchmarks for one date."""

from datetime import date, timedelta

from debtwall.data_sources.fred_client import FredClient, observations_url
from debtwall.ingestion.fred_observations import parse_observations
from debtwall.ingestion.raw_store import RawStore, fetch_with_cache
from debtwall.rates.benchmarks import BenchmarkSelection, select_benchmark

LOOKBACK_DAYS = 30  # covers weekends and holidays before the as-of date


def fetch_benchmark(
    client: FredClient, store: RawStore, series_id: str, as_of: date,
    vintage: date | None, max_staleness_days: int, refresh: bool = False,
) -> BenchmarkSelection:
    start = as_of - timedelta(days=LOOKBACK_DAYS)
    url = observations_url(series_id, start, as_of, vintage)
    key = f"{series_id}_{start}_{as_of}" + (f"_vintage{vintage}" if vintage else "")
    raw = fetch_with_cache(client, store, url, "observations", key, refresh)
    observations = parse_observations(store.read_verified(raw), series_id, raw.retrieved_at,
                                      raw.url)
    return select_benchmark(observations, series_id, as_of, max_staleness_days)
