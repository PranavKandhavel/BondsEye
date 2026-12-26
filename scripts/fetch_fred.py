"""Download (or reuse cached) FRED benchmark series and show the value at a date.

Run from the project root (needs FRED_API_KEY in .env):
    python scripts/fetch_fred.py --as-of 2023-12-31
    python scripts/fetch_fred.py --as-of 2023-12-31 --vintage   # strict point-in-time
    python scripts/fetch_fred.py --as-of 2023-12-31 --refresh

Raw responses are saved under data/raw/fred/ (ignored by Git) with a checksum.
The API key is never written to disk.
"""

import argparse
import sys
from datetime import date, timedelta
from pathlib import Path

from debtwall.config import MissingConfigurationError, get_settings, require_fred_api_key
from debtwall.data_sources.fred_client import FredClient, FredClientError, observations_url
from debtwall.ingestion.fred_observations import parse_observations
from debtwall.ingestion.raw_store import RawStore, fetch_with_cache
from debtwall.rates.benchmarks import BenchmarkUnavailableError, select_benchmark
from debtwall.rates.scenarios import indicative_refinancing_rate, load_scenario_set

ROOT = Path(__file__).parents[1]
LOOKBACK_DAYS = 30  # fetch a month of history so weekends and holidays are covered


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat, help="YYYY-MM-DD")
    parser.add_argument("--vintage", action="store_true",
                        help="request data as published on the as-of date (ALFRED)")
    parser.add_argument("--refresh", action="store_true", help="download even if cached")
    args = parser.parse_args()

    try:
        api_key = require_fred_api_key(get_settings())
    except MissingConfigurationError as exc:
        print(f"Cannot contact FRED: {exc}")
        return 1

    scenario_set = load_scenario_set()
    store = RawStore(ROOT / "data/raw", source="fred")
    start = args.as_of - timedelta(days=LOOKBACK_DAYS)
    vintage = args.as_of if args.vintage else None
    selections = {}
    with FredClient(api_key) as client:
        for series_id in (scenario_set.fixed_rate_benchmark, scenario_set.floating_rate_benchmark):
            url = observations_url(series_id, start, args.as_of, vintage)
            key = f"{series_id}_{start}_{args.as_of}" + (f"_vintage{vintage}" if vintage else "")
            try:
                raw = fetch_with_cache(client, store, url, "observations", key, args.refresh)
            except FredClientError as exc:
                print(f"{series_id}: {exc}")
                return 1
            observations = parse_observations(store.read_verified(raw), series_id,
                                              raw.retrieved_at, raw.url)
            try:
                sel = select_benchmark(observations, series_id, args.as_of,
                                       scenario_set.max_staleness_days)
            except BenchmarkUnavailableError as exc:
                print(f"{series_id}: {exc}")
                return 1
            selections[series_id] = sel
            print(f"{series_id}: {sel.value_percent}% observed {sel.observation.observation_date} "
                  f"(retrieved {raw.retrieved_at:%Y-%m-%d %H:%M} UTC)")
            for warning in sel.warnings:
                print(f"   ! {warning}")

    print(f"\nIndicative refinancing rates for new {scenario_set.fixed_rate_benchmark}-tenor "
          "fixed-rate debt (before any company-specific spread):")
    for scenario in scenario_set.scenarios.values():
        rate = indicative_refinancing_rate(selections[scenario_set.fixed_rate_benchmark], scenario)
        print(f"  {scenario.name:10} ({rate.observed_benchmark_percent}% "
              f"{rate.benchmark_shift_bps:+} bps) + {rate.spread_bps} bps = {rate.rate_percent}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
