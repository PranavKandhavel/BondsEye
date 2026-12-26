"""Benchmark selection, spread assumptions and scenario-rate tests.

Expected rates are calculated by hand in the comments.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.ingestion.fred_observations import BenchmarkObservation, illustrative_observation
from debtwall.rates.benchmarks import (
    BenchmarkUnavailableError,
    UnknownBenchmarkError,
    get_benchmark_series,
    select_benchmark,
)
from debtwall.rates.scenarios import (
    RateScenario,
    ScenarioConfigError,
    SpreadAssumption,
    SpreadBasis,
    bps_to_percent,
    indicative_refinancing_rate,
    load_scenario_set,
)

AS_OF = date(2023, 12, 31)  # a Sunday


def obs(d: date, value: str | None, vintage: date = date(2023, 12, 31)) -> BenchmarkObservation:
    return BenchmarkObservation("DGS5", d, None if value is None else Decimal(value),
                                vintage, vintage, None, "https://example/fred")


def spread(bps: int) -> SpreadAssumption:
    return SpreadAssumption(Decimal(bps), SpreadBasis.ANALYST_ASSUMPTION, "test")


def scenario(shift: int, bps: int, share: str = "1") -> RateScenario:
    return RateScenario("t", "", Decimal(shift), spread(bps), Decimal(share))


# --- benchmark selection ---------------------------------------------------

def test_picks_latest_value_on_or_before_as_of_and_skips_missing() -> None:
    observations = [obs(date(2023, 12, 28), "3.80"), obs(date(2023, 12, 29), "3.84"),
                    obs(date(2024, 1, 2), "3.93")]  # after as-of: must be ignored
    sel = select_benchmark(observations, "DGS5", AS_OF)
    assert sel.value_percent == Decimal("3.84")
    assert sel.staleness_days == 2
    assert any("2 day(s)" in w for w in sel.warnings)


def test_missing_dot_value_is_skipped_not_zero() -> None:
    sel = select_benchmark([obs(date(2023, 12, 28), "3.80"), obs(date(2023, 12, 29), None)],
                           "DGS5", AS_OF)
    assert sel.value_percent == Decimal("3.80")


def test_no_observation_raises() -> None:
    with pytest.raises(BenchmarkUnavailableError):
        select_benchmark([obs(date(2024, 1, 2), "3.93")], "DGS5", AS_OF)


def test_stale_observation_raises() -> None:
    with pytest.raises(BenchmarkUnavailableError, match="days"):
        select_benchmark([obs(date(2023, 12, 1), "4.2")], "DGS5", AS_OF, max_staleness_days=7)


def test_later_vintage_is_flagged_as_possible_hindsight() -> None:
    sel = select_benchmark([obs(date(2023, 12, 29), "3.84", vintage=date(2026, 1, 5))],
                           "DGS5", AS_OF)
    assert any("vintage" in w for w in sel.warnings)


def test_illustrative_value_is_flagged() -> None:
    sel = select_benchmark([illustrative_observation("DGS5", AS_OF, Decimal("4"))], "DGS5", AS_OF)
    assert any("ILLUSTRATIVE" in w for w in sel.warnings)


def test_policy_rate_and_unknown_series_are_rejected() -> None:
    with pytest.raises(UnknownBenchmarkError, match="context only"):
        get_benchmark_series("DFF")
    with pytest.raises(UnknownBenchmarkError):
        get_benchmark_series("BAMLH0A0HYM2")  # a spread index, not a benchmark


# --- scenario rate (hand-calculated) ---------------------------------------

def test_bps_conversion() -> None:
    assert bps_to_percent(Decimal(450)) == Decimal("4.5")
    assert bps_to_percent(Decimal(1)) == Decimal("0.01")


def test_indicative_rate_base() -> None:
    # 3.84% + 0 bps + 450 bps = 3.84% + 4.50% = 8.34%
    sel = select_benchmark([obs(date(2023, 12, 29), "3.84")], "DGS5", AS_OF)
    rate = indicative_refinancing_rate(sel, scenario(0, 450))
    assert rate.rate_percent == Decimal("8.34")
    assert rate.stressed_benchmark_percent == Decimal("3.84")
    assert any("analyst assumption" in w for w in rate.warnings)


def test_indicative_rate_adverse_shift() -> None:
    # (3.84% + 1.00%) + 7.50% = 12.34%
    sel = select_benchmark([obs(date(2023, 12, 29), "3.84")], "DGS5", AS_OF)
    assert indicative_refinancing_rate(sel, scenario(100, 750)).rate_percent == Decimal("12.34")


def test_negative_stressed_benchmark_is_refused_not_floored() -> None:
    sel = select_benchmark([obs(date(2023, 12, 29), "0.30")], "DGS5", AS_OF)
    with pytest.raises(ScenarioConfigError, match="negative"):
        indicative_refinancing_rate(sel, scenario(-50, 300))


# --- assumption validation ----------------------------------------------------

def test_spread_needs_rationale_and_evidence_for_non_analyst_basis() -> None:
    with pytest.raises(ScenarioConfigError):
        SpreadAssumption(Decimal(300), SpreadBasis.ANALYST_ASSUMPTION, " ")
    with pytest.raises(ScenarioConfigError, match="evidence"):
        SpreadAssumption(Decimal(300), SpreadBasis.COMPANY_EVIDENCE, "recent bond")
    with pytest.raises(ScenarioConfigError):
        SpreadAssumption(Decimal(-1), SpreadBasis.ANALYST_ASSUMPTION, "x")


def test_refinance_share_bounds() -> None:
    with pytest.raises(ScenarioConfigError):
        scenario(0, 300, "1.1")


def test_default_config_loads() -> None:
    s = load_scenario_set()
    assert s.fixed_rate_benchmark == "DGS5" and s.floating_rate_benchmark == "SOFR"
    assert set(s.scenarios) == {"optimistic", "base", "adverse"}
    assert s.scenarios["adverse"].refinance_share == Decimal("0.5")


def test_company_spread_override(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text(
        '[benchmark]\nfixed_rate_series="DGS5"\nfloating_rate_series="SOFR"\n'
        '[[scenarios]]\nname="base"\nbenchmark_shift_bps=0\nspread_bps=450\nrefinance_share=1\n'
        'rationale="r"\n'
        '[[company_spreads]]\ncompany_id="X"\nscenario="base"\nspread_bps=900\n'
        'basis="company_evidence"\nrationale="new bond"\nevidence="8-K 2023-11-01"\n',
        encoding="utf-8",
    )
    s = load_scenario_set(path)
    assert s.scenario_for("X", "base").spread.spread_bps == Decimal(900)
    assert s.scenario_for("Y", "base").spread.spread_bps == Decimal(450)
    with pytest.raises(ScenarioConfigError):
        s.scenario_for("X", "nope")


def test_config_rejects_unsuitable_benchmark(tmp_path: Path) -> None:
    path = tmp_path / "s.toml"
    path.write_text('scenarios=[]\n[benchmark]\nfixed_rate_series="DFF"\n'
                    'floating_rate_series="SOFR"\n', encoding="utf-8")
    with pytest.raises(UnknownBenchmarkError):
        load_scenario_set(path)
