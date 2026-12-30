"""Run a point-in-time backtest (default: Spirit Airlines at 31 Dec 2023).

Prerequisites (see docs/backtest_findings.md, "How to complete the run"):
  1. SEC_USER_AGENT and FRED_API_KEY in .env
  2. python scripts/verify_companies.py, then mark the CIK verified
  3. python scripts/ingest_sec.py --company SPIRIT
  4. Enter items Company Facts lacks (maturity buckets, credit facilities) in
     data/manual/, from filings dated on or before the cutoff, and verify
     material figures in data/verification/verification_log.csv

Run from the project root:
    python scripts/run_backtest.py
    python scripts/run_backtest.py --compare-outcome      # AFTER reviewing the run
    python scripts/run_backtest.py --illustrative 3.84 5.38   # offline rehearsal: INVALID run

The manifest is written to data/backtests/<name>/manifest.json.
"""

import argparse
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from debtwall.analysis import MarketInputs, illustrative_market_inputs
from debtwall.backtest.runner import (
    BacktestInputs,
    analyse_backtest,
    BacktestSpecError,
    LookAheadError,
    describe_inputs,
    load_backtest_spec,
    run_backtest,
    write_manifest,
)
from debtwall.backtest.sensitivity import (
    buffer_sensitivity,
    is_stable,
    spread_sensitivity,
    threshold_sensitivity,
)
from debtwall.config import MissingConfigurationError, get_settings, require_fred_api_key
from debtwall.data_sources.fred_client import FredClient, FredClientError
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.ingestion.raw_store import RawStore
from debtwall.ingestion.sec_pipeline import prepare_analysis_records
from debtwall.models.debt import CreditFacility
from debtwall.rates.benchmarks import BenchmarkUnavailableError
from debtwall.rates.fred_benchmarks import fetch_benchmark
from debtwall.rates.scenarios import DEFAULT_SCENARIO_FILE, load_scenario_set
from debtwall.reporting.formatting import badge_text
from debtwall.risk.config import DEFAULT_RISK_FILE, load_risk_config

ROOT = Path(__file__).parents[1]
DEFAULT_SPEC = ROOT / "config/backtests/spirit_2023.toml"


def git_commit() -> str | None:
    try:
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, check=True)
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                               text=True, check=True).stdout.strip()
        return out.stdout.strip() + ("-dirty" if dirty else "")
    except (OSError, subprocess.CalledProcessError):
        return None


def market_from_fred(scenario_set, cutoff, refresh: bool) -> MarketInputs:
    api_key = require_fred_api_key(get_settings())
    store = RawStore(ROOT / "data/raw", source="fred")
    with FredClient(api_key) as client:
        # Vintage = cutoff: the data exactly as published on that date.
        fixed, floating = (
            fetch_benchmark(client, store, sid, cutoff, cutoff,
                            scenario_set.max_staleness_days, refresh)
            for sid in (scenario_set.fixed_rate_benchmark, scenario_set.floating_rate_benchmark))
    return MarketInputs(fixed, floating)


def main() -> int:
    # Label badges use symbols (e.g. ✕) that the Windows cp1252 console cannot encode.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    parser.add_argument("--outcome", type=Path, default=None,
                        help="outcome file (default: <spec>_outcome.toml)")
    parser.add_argument("--compare-outcome", action="store_true")
    parser.add_argument("--illustrative", nargs=2, metavar=("FIXED_PCT", "FLOATING_PCT"),
                        help="hand-entered benchmarks for an offline rehearsal (INVALID run)")
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()

    spec = load_backtest_spec(args.spec)
    scenario_set, risk_config = load_scenario_set(), load_risk_config()

    records = prepare_analysis_records(
        spec.company_id, spec.cutoff, ROOT / "data/processed/sec",
        manual_facts_path=ROOT / "data/manual/manual_facts.csv",
        verification_log_path=ROOT / "data/verification/verification_log.csv",
        manual_maturities_path=ROOT / "data/manual/debt_maturities.csv",
    )
    facilities_path = ROOT / "data/manual/credit_facilities.csv"
    facilities = [f for f in load_records_from_csv(facilities_path, CreditFacility)
                  if f.company_id == spec.company_id and f.as_of_date == spec.period_end
                  and f.filing_date <= spec.cutoff] if facilities_path.exists() else []
    inputs = BacktestInputs(tuple(records.facts), tuple(records.maturities),
                            tuple(facilities) or None)

    try:
        if args.illustrative:
            market = illustrative_market_inputs(scenario_set, spec.cutoff,
                                                Decimal(args.illustrative[0]),
                                                Decimal(args.illustrative[1]))
        else:
            market = market_from_fred(scenario_set, spec.cutoff, args.refresh)
    except (MissingConfigurationError, FredClientError, BenchmarkUnavailableError) as exc:
        print(f"Cannot get benchmarks: {exc}")
        return 1

    config_files = {"scenarios": DEFAULT_SCENARIO_FILE, "risk_thresholds": DEFAULT_RISK_FILE,
                    "backtest_spec": args.spec}
    try:
        result = run_backtest(spec, inputs, market, scenario_set, risk_config, config_files,
                              git_commit())
    except (BacktestSpecError, LookAheadError) as exc:
        print(f"Backtest not run: {exc}")
        return 1

    path, previous = write_manifest(result, ROOT / "data/backtests" / spec.name)
    a = result.analysis
    print(f"== Backtest {spec.name}: {spec.company_id}, information cutoff {spec.cutoff} ==")
    for w in result.warnings:
        print(f"!! {w}")
    print("\n1. What the model knew at the cutoff")
    for line in describe_inputs(inputs, spec):
        print(f"   {line}")
    print(f"   Benchmarks: {market.fixed.series.series_id} {market.fixed.value_percent}% "
          f"({market.fixed.observation.observation_date}), {market.floating.series.series_id} "
          f"{market.floating.value_percent}%")
    print(f"\n2. Screening result: {badge_text(a.assessment.label)}")
    print(f"   {a.assessment.summary}")
    print(f"   Relationship view: {a.assessment.priority.value}")

    print("\n3. Sensitivity (does the label depend on one assumption?)")
    rows = threshold_sensitivity(a, risk_config)
    rows += buffer_sensitivity(a, risk_config, [Decimal(0), Decimal(500), Decimal(1000)])

    rows += spread_sensitivity(
        lambda ss: analyse_backtest(spec, inputs, market, ss, risk_config), scenario_set, risk_config.stressed_coverage_scenario,
                               [Decimal(s) for s in (300, 450, 750, 1200)])
    for r in rows:
        print(f"   {r.setting:34} {badge_text(r.label):20} flags: {', '.join(r.flagged) or '-'}")
    print(f"   Label stable across these checks: {is_stable(rows)}")

    print(f"\nManifest: {path}  fingerprint {result.fingerprint[:16]}…")
    if previous and previous != result.fingerprint:
        print("   NOTE: differs from the previous run's fingerprint: inputs, configs or code changed")

    if args.compare_outcome:
        # Imported here on purpose: the outcome is used only after the run.
        from debtwall.backtest.outcome import compare_with_outcome, load_outcome
        outcome_path = args.outcome or args.spec.with_name(args.spec.stem + "_outcome.toml")
        c = compare_with_outcome(result, load_outcome(outcome_path))
        print("\n4. OUTCOME COMPARISON (not a model input)")
        print(f"   {c.statement}")
        print("   What the model could and could not see:")
        for f in c.factors:
            print(f"     [{f.status:16}] {f.factor}: {f.how}")
        for caveat in c.caveats:
            print(f"   * {caveat}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
