"""Backtest machinery: look-ahead guard, reproducibility, outcome separation,
sensitivity. Uses the FICTIONAL sample (Alpha filed 2026-02-12, Beta 2026-03-02)."""

import inspect
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.analysis import (
    MarketInputs,
    illustrative_market_inputs,
    load_sample_dataset,
)
from debtwall.backtest import runner
from debtwall.backtest.outcome import Captured, Outcome, OutcomeError, compare_with_outcome
from debtwall.backtest.runner import (
    NOT_VALID_WARNING,
    BacktestInputs,
    BacktestSpec,
    BacktestSpecError,
    LookAheadError,
    analyse_backtest,
    load_backtest_spec,
    run_backtest,
    write_manifest,
)
from debtwall.backtest.sensitivity import (
    buffer_sensitivity,
    is_stable,
    scale_thresholds,
    spread_sensitivity,
    threshold_sensitivity,
)
from debtwall.ingestion.fred_observations import BenchmarkObservation
from debtwall.rates.benchmarks import select_benchmark
from debtwall.rates.scenarios import load_scenario_set
from debtwall.risk.config import load_risk_config
from debtwall.risk.rules import RiskLabel

D = Decimal
ROOT = Path(__file__).parents[2]
DS = load_sample_dataset()
SS = load_scenario_set()
RC = load_risk_config()
SPEC = BacktestSpec("alpha_test", "ALPHA", date(2026, 6, 30), date(2025, 12, 31), 1, "test")


def inputs(company: str = "ALPHA") -> BacktestInputs:
    return BacktestInputs(
        facts=tuple(nf.fact for nf in DS.facts if nf.fact.company_id == company),
        maturities=tuple(m for m in DS.maturities if m.company_id == company),
        facilities=tuple(f for f in DS.facilities if f.company_id == company),
        lease_maturities=tuple(e for e in DS.lease_maturities if e.company_id == company),
    )


def fred_market(as_of: date, vintage: date) -> MarketInputs:
    """Benchmarks that look like FRED data (not illustrative), for guard tests."""
    def sel(series_id: str, value: str):
        obs = BenchmarkObservation(series_id, as_of, D(value), vintage, vintage, None,
                                   "https://api.stlouisfed.org/fred/series/observations?x")
        return select_benchmark([obs], series_id, as_of)
    return MarketInputs(sel("DGS5", "3.80"), sel("SOFR", "4.30"))


MARKET = fred_market(SPEC.cutoff, SPEC.cutoff)


def test_runs_and_matches_known_alpha_result() -> None:
    result = run_backtest(SPEC, inputs(), MARKET, SS, RC)
    assert result.analysis.assessment.label == RiskLabel.WATCH  # leverage 4.69x
    assert result.is_valid and result.manifest["valid"]
    assert result.manifest["inputs"]["facts"]  # every fact used is listed
    assert all(r["filing_date"] <= "2026-06-30" for r in result.manifest["inputs"]["facts"])


def test_record_filed_after_cutoff_is_refused() -> None:
    early = replace(SPEC, cutoff=date(2026, 1, 31))  # Alpha's 10-K was filed 2026-02-12
    with pytest.raises(LookAheadError, match="filed 2026-02-12"):
        run_backtest(early, inputs(), fred_market(early.cutoff, early.cutoff), SS, RC)


def test_benchmark_observed_after_cutoff_is_refused() -> None:
    with pytest.raises(LookAheadError, match="benchmark"):
        run_backtest(SPEC, inputs(), fred_market(date(2026, 7, 1), date(2026, 7, 1)), SS, RC)


def test_later_vintage_is_warned_and_illustrative_marks_run_invalid() -> None:
    late = run_backtest(SPEC, inputs(), fred_market(SPEC.cutoff, date(2026, 12, 1)), SS, RC)
    assert any("vintage" in w for w in late.warnings)
    illustrative = illustrative_market_inputs(SS, SPEC.cutoff, D("3.80"), D("4.30"))
    result = run_backtest(SPEC, inputs(), illustrative, SS, RC)
    assert NOT_VALID_WARNING in result.warnings and not result.is_valid


def test_same_inputs_give_same_fingerprint(tmp_path: Path) -> None:
    configs = {"scenarios": ROOT / "config/refinancing_scenarios.toml"}
    first = run_backtest(SPEC, inputs(), MARKET, SS, RC, configs, "abc")
    second = run_backtest(SPEC, inputs(), MARKET, SS, RC, configs, "def")
    assert first.fingerprint == second.fingerprint  # code_version is not in the fingerprint
    _, previous = write_manifest(first, tmp_path)
    assert previous is None
    _, previous = write_manifest(second, tmp_path)
    assert previous == first.fingerprint


def test_changed_assumption_changes_fingerprint() -> None:
    from debtwall.analysis import with_scenario_changes
    other = with_scenario_changes(SS, "base", spread_bps=D(900))
    assert run_backtest(SPEC, inputs(), MARKET, SS, RC).fingerprint != \
        run_backtest(SPEC, inputs(), MARKET, other, RC).fingerprint


def test_missing_period_and_bad_spec_are_refused(tmp_path: Path) -> None:
    with pytest.raises(BacktestSpecError, match="no ALPHA facts"):
        run_backtest(replace(SPEC, period_end=date(2024, 12, 31)), inputs(), MARKET, SS, RC)
    with pytest.raises(BacktestSpecError):
        BacktestSpec("x", "A", date(2023, 12, 31), date(2024, 12, 31), 1, "")
    bad = tmp_path / "s.toml"
    bad.write_text("[backtest]\nname='x'\ncompany_id='A'\ncutoff=2023-12-31\n"
                   "period_end=2022-12-31\n[outcome]\nevent_date=2024-01-01\n", encoding="utf-8")
    with pytest.raises(BacktestSpecError, match="outcome"):
        load_backtest_spec(bad)


def test_spirit_spec_loads_with_fy2022_period() -> None:
    spec = load_backtest_spec(ROOT / "config/backtests/spirit_2023.toml")
    assert (spec.cutoff, spec.period_end) == (date(2023, 12, 31), date(2022, 12, 31))


def test_runner_cannot_see_the_outcome() -> None:
    assert "outcome" not in inspect.signature(run_backtest).parameters
    assert "backtest.outcome" not in inspect.getsource(runner)


# --- outcome comparison -------------------------------------------------------

def outcome(event: date = date(2027, 3, 1), company: str = "ALPHA") -> Outcome:
    return Outcome(company, "Chapter 11 bankruptcy filing", event, "unverified", "test source")


def test_watch_comparison_wording_and_lead_time() -> None:
    c = compare_with_outcome(run_backtest(SPEC, inputs(), MARKET, SS, RC), outcome())
    assert c.lead_time_days == (date(2027, 3, 1) - date(2026, 6, 30)).days
    assert "only a Watch flag" in c.statement
    assert any(f.status == Captured.NO for f in c.factors)
    assert any("anecdote" in cv for cv in c.caveats)


def test_at_risk_comparison_never_claims_prediction() -> None:
    beta = replace(SPEC, name="beta", company_id="BETA")
    c = compare_with_outcome(run_backtest(beta, inputs("BETA"), MARKET, SS, RC),
                             outcome(company="BETA"))
    assert c.label == RiskLabel.AT_RISK
    assert "not evidence that the model predicted" in c.statement


def test_outcome_must_be_later_and_same_company() -> None:
    result = run_backtest(SPEC, inputs(), MARKET, SS, RC)
    with pytest.raises(OutcomeError, match="not after"):
        compare_with_outcome(result, outcome(event=date(2026, 6, 30)))
    with pytest.raises(OutcomeError):
        compare_with_outcome(result, outcome(company="BETA"))


# --- sensitivity ---------------------------------------------------------------

def test_scale_thresholds_direction() -> None:
    strict = scale_thresholds(RC, D("1.2"))
    assert strict.liquidity.watch_below == D("1.8")     # 1.5 x 1.2: flags more
    assert strict.leverage.watch_above == D("4") / D("1.2")  # 4.0 / 1.2: flags more
    assert strict.funding_gap.at_risk_below == 0        # 0 x s stays 0


def test_threshold_sensitivity_reveals_alpha_depends_on_leverage_line() -> None:
    a = analyse_backtest(SPEC, inputs(), MARKET, SS, RC)
    rows = threshold_sensitivity(a, RC)
    # Looser (x0.8): leverage Watch line 5.0x > 4.69x -> Safe. Stricter (x1.2) -> still Watch.
    assert [r.label for r in rows] == [RiskLabel.SAFE, RiskLabel.WATCH, RiskLabel.WATCH]
    assert not is_stable(rows)


def test_buffer_and_spread_sensitivity() -> None:
    a = analyse_backtest(SPEC, inputs(), MARKET, SS, RC)
    # Adverse liquidity after repayment 2,400: a 3,000 buffer makes it -600 -> At risk.
    rows = buffer_sensitivity(a, RC, [D(0), D(3000)])
    assert [r.label for r in rows] == [RiskLabel.WATCH, RiskLabel.AT_RISK]
    spread_rows = spread_sensitivity(lambda ss: analyse_backtest(SPEC, inputs(), MARKET, ss, RC),
                                     SS, "base", [D(450), D(5000)])
    assert "stressed_coverage" in spread_rows[1].flagged
