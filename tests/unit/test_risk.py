"""Risk rules: every threshold boundary, every not-meaningful path, missing data."""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.metrics.result import (
    MetricResult,
    MetricUnit,
    calculated,
    insufficient_data,
    not_meaningful,
)
from debtwall.risk.assessment import (
    NeedBand,
    Priority,
    assess_company,
    ranked_review_list,
    refinancing_need,
    relationship_priority,
)
from debtwall.risk.config import (
    HigherIsWorse,
    LowerIsWorse,
    RiskConfigError,
    load_risk_config,
)
from debtwall.risk.rules import (
    Dimension,
    DimensionAssessment,
    RiskLabel,
    assess_concentration,
    assess_funding_gap,
    assess_leverage,
    assess_liquidity,
    assess_stressed_coverage,
    label_higher_is_worse,
    label_lower_is_worse,
    overall_label,
)
from debtwall.stress_testing.engine import StressAssumptions, StressResult
from debtwall.metrics.result import MetricStatus

D = Decimal
AS_OF = date(2025, 12, 31)
LOW = LowerIsWorse(D("1.0"), D("1.5"), "test")
HIGH = HigherIsWorse(D("6"), D("4"), "test")
CONFIG = load_risk_config()


def x(name: str, value: str) -> MetricResult:
    return calculated(name, D(value), MetricUnit.TIMES, "f", {"a": D(1)})


def stress(metrics: dict[str, MetricResult], ebit: str | None = "100",
           share: str = "0.5") -> StressResult:
    a = StressAssumptions("s", D(8), D(0), D(share), 1, D(4))
    return StressResult("T", AS_OF, "instrument_level", MetricStatus.CALCULATED, "", a,
                        ebit=None if ebit is None else D(ebit), metrics=metrics)


# --- boundaries: a value exactly at a threshold gets the better label --------

@pytest.mark.parametrize("value, expected", [
    ("0.99", RiskLabel.AT_RISK), ("1.0", RiskLabel.WATCH), ("1.49", RiskLabel.WATCH),
    ("1.5", RiskLabel.SAFE), ("3", RiskLabel.SAFE),
])
def test_lower_is_worse_boundaries(value: str, expected: RiskLabel) -> None:
    assert label_lower_is_worse(D(value), LOW) == expected


@pytest.mark.parametrize("value, expected", [
    ("3.9", RiskLabel.SAFE), ("4", RiskLabel.SAFE), ("4.01", RiskLabel.WATCH),
    ("6", RiskLabel.WATCH), ("6.01", RiskLabel.AT_RISK),
])
def test_higher_is_worse_boundaries(value: str, expected: RiskLabel) -> None:
    assert label_higher_is_worse(D(value), HIGH) == expected


# --- each dimension ------------------------------------------------------------

def test_liquidity_drivers_and_states() -> None:
    a = assess_liquidity({"liquidity_coverage": x("liquidity_coverage", "1.2")}, LOW)
    assert a.label == RiskLabel.WATCH and "1.20x" in a.driver and "Watch below 1.50x" in a.driver
    nothing_due = not_meaningful("liquidity_coverage", MetricUnit.TIMES, "f", {}, "none due")
    assert assess_liquidity({"liquidity_coverage": nothing_due}, LOW).label == RiskLabel.SAFE
    missing = insufficient_data("liquidity_coverage", MetricUnit.TIMES, "f", {"cash": None})
    a = assess_liquidity({"liquidity_coverage": missing}, LOW)
    assert a.label == RiskLabel.INSUFFICIENT_DATA and "cash" in a.driver
    assert assess_liquidity({}, LOW).label == RiskLabel.INSUFFICIENT_DATA


def test_stressed_coverage_operating_loss_is_at_risk() -> None:
    nm = not_meaningful("stressed_interest_coverage", MetricUnit.TIMES, "f", {}, "loss")
    a = assess_stressed_coverage(stress({"stressed_interest_coverage": nm}, ebit="-50"),
                                 "base", LOW)
    assert a.label == RiskLabel.AT_RISK and "Operating loss" in a.driver


def test_stressed_coverage_zero_interest_is_safe() -> None:
    nm = not_meaningful("stressed_interest_coverage", MetricUnit.TIMES, "f", {}, "no interest")
    a = assess_stressed_coverage(stress({"stressed_interest_coverage": nm}), "base", LOW)
    assert a.label == RiskLabel.SAFE


def test_stressed_coverage_missing_scenario_is_insufficient() -> None:
    a = assess_stressed_coverage(None, "base", LOW)
    assert a.label == RiskLabel.INSUFFICIENT_DATA and "'base'" in a.driver


def test_stressed_coverage_value() -> None:
    m = x("stressed_interest_coverage", "2.0")
    a = assess_stressed_coverage(stress({"stressed_interest_coverage": m}), "base",
                                 LowerIsWorse(D("1.5"), D("2.5"), "t"))
    assert a.label == RiskLabel.WATCH and "'base'" in a.driver


def test_negative_ebitda_is_at_risk_not_low_leverage() -> None:
    nm = not_meaningful("debt_to_ebitda", MetricUnit.TIMES, "f", {}, "EBITDA <= 0")
    assert assess_leverage({"debt_to_ebitda": nm}, HIGH).label == RiskLabel.AT_RISK


def test_concentration_can_only_raise_watch() -> None:
    t = CONFIG.concentration
    assert t.at_risk_above is None
    m = calculated("peak_year_share", D(95), MetricUnit.PERCENT, "f", {"a": D(1)})
    assert assess_concentration({"peak_year_share": m}, t).label == RiskLabel.WATCH


def test_funding_gap_with_and_without_buffer() -> None:
    liq = calculated("liquidity_after_repayment", D(100), MetricUnit.USD_MILLIONS, "f",
                     {"a": D(1)})
    t = LowerIsWorse(D(0), None, "t")
    s = stress({"liquidity_after_repayment": liq})
    assert assess_funding_gap(s, "adverse", t, D(0)).label == RiskLabel.SAFE
    # Keeping a 150 buffer: 100 - 150 = -50 -> At risk.
    a = assess_funding_gap(s, "adverse", t, D(150))
    assert a.label == RiskLabel.AT_RISK and a.value == D(-50) and "50%" in a.driver


def test_funding_gap_exactly_zero_is_not_flagged() -> None:
    liq = calculated("liquidity_after_repayment", D(0), MetricUnit.USD_MILLIONS, "f", {"a": D(1)})
    a = assess_funding_gap(stress({"liquidity_after_repayment": liq}), "adverse",
                           LowerIsWorse(D(0), None, "t"), D(0))
    assert a.label == RiskLabel.SAFE


# --- overall label ---------------------------------------------------------------

def dim(label: RiskLabel) -> DimensionAssessment:
    return DimensionAssessment(Dimension.LIQUIDITY, label, "m", None, "x", "", "driver.")


@pytest.mark.parametrize("labels, expected", [
    ([RiskLabel.SAFE, RiskLabel.SAFE], RiskLabel.SAFE),
    ([RiskLabel.SAFE, RiskLabel.WATCH], RiskLabel.WATCH),
    ([RiskLabel.WATCH, RiskLabel.INSUFFICIENT_DATA], RiskLabel.INSUFFICIENT_DATA),
    ([RiskLabel.SAFE, RiskLabel.INSUFFICIENT_DATA], RiskLabel.INSUFFICIENT_DATA),
    ([RiskLabel.INSUFFICIENT_DATA, RiskLabel.AT_RISK], RiskLabel.AT_RISK),
    ([], RiskLabel.INSUFFICIENT_DATA),
])
def test_overall_label_precedence(labels: list[RiskLabel], expected: RiskLabel) -> None:
    assert overall_label([dim(label) for label in labels]) == expected


def test_all_missing_never_gives_safe() -> None:
    a = assess_company("T", AS_OF, {}, {}, CONFIG)
    assert a.label == RiskLabel.INSUFFICIENT_DATA
    assert a.priority == Priority.COMPLETE_DATA_FIRST
    assert a.summary.startswith("Insufficient data — Not assessed:")


# --- views and ranking ---------------------------------------------------------------

def usd(name: str, value: str) -> MetricResult:
    return calculated(name, D(value), MetricUnit.USD_MILLIONS, "f", {"a": D(1)})


def test_refinancing_need_band_boundary() -> None:
    at = refinancing_need({"maturities_within_horizon": usd("m", "500"),
                           "available_liquidity": usd("l", "1000")}, CONFIG)
    assert at.band == NeedBand.LARGE and at.share_of_available_liquidity == D(50)
    below = refinancing_need({"maturities_within_horizon": usd("m", "499.9")}, CONFIG)
    assert below.band == NeedBand.SMALL and below.share_of_available_liquidity is None
    assert refinancing_need({}, CONFIG).band == NeedBand.UNKNOWN


@pytest.mark.parametrize("label, band, expected", [
    (RiskLabel.SAFE, NeedBand.LARGE, Priority.DISCUSS_REFINANCING),
    (RiskLabel.WATCH, NeedBand.LARGE, Priority.DISCUSS_REFINANCING),
    (RiskLabel.AT_RISK, NeedBand.LARGE, Priority.CREDIT_REVIEW_FIRST),
    (RiskLabel.AT_RISK, NeedBand.SMALL, Priority.MONITOR),
    (RiskLabel.INSUFFICIENT_DATA, NeedBand.LARGE, Priority.COMPLETE_DATA_FIRST),
    (RiskLabel.SAFE, NeedBand.UNKNOWN, Priority.COMPLETE_DATA_FIRST),
])
def test_priority_matrix(label: RiskLabel, band: NeedBand, expected: Priority) -> None:
    from debtwall.risk.assessment import RefinancingNeed
    assert relationship_priority(label, RefinancingNeed(None, None, band, ""))[0] == expected


def test_ranking_is_by_severity_then_flags_then_need_then_id() -> None:
    base = assess_company("B", AS_OF, {}, {}, CONFIG)  # insufficient data
    safe = replace(base, company_id="S", label=RiskLabel.SAFE, dimensions=(dim(RiskLabel.SAFE),))
    watch1 = replace(base, company_id="W1", label=RiskLabel.WATCH,
                     dimensions=(dim(RiskLabel.WATCH),))
    watch2 = replace(base, company_id="W2", label=RiskLabel.WATCH,
                     dimensions=(dim(RiskLabel.WATCH), dim(RiskLabel.WATCH)))
    risk = replace(base, company_id="R", label=RiskLabel.AT_RISK,
                   dimensions=(dim(RiskLabel.AT_RISK),))
    order = [a.company_id for a in ranked_review_list([safe, watch1, base, watch2, risk])]
    assert order == ["R", "B", "W2", "W1", "S"]


# --- config ------------------------------------------------------------------------

def test_threshold_order_and_rationale_validated() -> None:
    with pytest.raises(RiskConfigError):
        LowerIsWorse(D(2), D(1), "t")
    with pytest.raises(RiskConfigError):
        HigherIsWorse(D(3), D(4), "t")
    with pytest.raises(RiskConfigError):
        LowerIsWorse(D(1), D(2), " ")


def test_default_config_values() -> None:
    assert CONFIG.stressed_coverage_scenario == "base"
    assert CONFIG.funding_gap_scenario == "adverse"
    assert CONFIG.minimum_cash_buffer == 0


def test_missing_section_is_reported(tmp_path: Path) -> None:
    p = tmp_path / "r.toml"
    p.write_text("[liquidity]\nat_risk_below=1\nwatch_below=2\nrationale='x'\n", encoding="utf-8")
    with pytest.raises(RiskConfigError, match="missing"):
        load_risk_config(p)
