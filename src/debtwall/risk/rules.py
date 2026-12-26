"""Transparent screening rules: each dimension gets a label AND a driver sentence.

Labels:
- SAFE: no screening flag raised on the configured thresholds. NOT "safe to lend".
- WATCH: a measure is in the warning band.
- AT_RISK: a measure is in the risk band, or a condition (operating loss,
  negative EBITDA, funding gap) makes the ratio meaningless and is bad in itself.
- INSUFFICIENT_DATA: the measure could not be assessed. Never shown as Safe.

A label is a screening flag, not a credit rating, and not a default prediction.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from debtwall.metrics.result import MetricResult, MetricStatus
from debtwall.risk.config import HigherIsWorse, LowerIsWorse, RiskConfig
from debtwall.stress_testing.engine import StressResult


class RiskLabel(StrEnum):
    SAFE = "Safe"
    WATCH = "Watch"
    AT_RISK = "At risk"
    INSUFFICIENT_DATA = "Insufficient data"


class Dimension(StrEnum):
    LIQUIDITY = "liquidity"
    STRESSED_COVERAGE = "stressed_coverage"
    LEVERAGE = "leverage"
    CONCENTRATION = "concentration"
    FUNDING_GAP = "funding_gap"


DIMENSION_TITLES = {
    Dimension.LIQUIDITY: "Liquidity vs maturities",
    Dimension.STRESSED_COVERAGE: "Interest coverage after refinancing stress",
    Dimension.LEVERAGE: "Leverage (borrowings / EBITDA)",
    Dimension.CONCENTRATION: "Maturity concentration",
    Dimension.FUNDING_GAP: "Funding gap if lenders refinance only part",
}


@dataclass(frozen=True)
class DimensionAssessment:
    dimension: Dimension
    label: RiskLabel
    metric_name: str
    value: Decimal | None
    unit: str
    threshold_text: str
    driver: str  # one sentence an analyst can read out


def fmt(value: Decimal, unit: str) -> str:
    if unit == "x":
        return f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP)}x"
    if unit == "%":
        return f"{value.quantize(Decimal('0.1'), ROUND_HALF_UP)}%"
    return f"{value.quantize(Decimal('1'), ROUND_HALF_UP):,} USD m"


def label_lower_is_worse(value: Decimal, t: LowerIsWorse) -> RiskLabel:
    if t.at_risk_below is not None and value < t.at_risk_below:
        return RiskLabel.AT_RISK
    if t.watch_below is not None and value < t.watch_below:
        return RiskLabel.WATCH
    return RiskLabel.SAFE


def label_higher_is_worse(value: Decimal, t: HigherIsWorse) -> RiskLabel:
    if t.at_risk_above is not None and value > t.at_risk_above:
        return RiskLabel.AT_RISK
    if t.watch_above is not None and value > t.watch_above:
        return RiskLabel.WATCH
    return RiskLabel.SAFE


def _lower_text(t: LowerIsWorse, unit: str) -> str:
    parts = []
    if t.at_risk_below is not None:
        parts.append(f"At risk below {fmt(t.at_risk_below, unit)}")
    if t.watch_below is not None:
        parts.append(f"Watch below {fmt(t.watch_below, unit)}")
    return "; ".join(parts)


def _higher_text(t: HigherIsWorse, unit: str) -> str:
    parts = []
    if t.at_risk_above is not None:
        parts.append(f"At risk above {fmt(t.at_risk_above, unit)}")
    if t.watch_above is not None:
        parts.append(f"Watch above {fmt(t.watch_above, unit)}")
    return "; ".join(parts)


def _band_words(label: RiskLabel) -> str:
    return {
        RiskLabel.AT_RISK: "is in the At-risk band",
        RiskLabel.WATCH: "is in the Watch band",
        RiskLabel.SAFE: "is outside the warning bands",
    }[label]


def _insufficient(dim: Dimension, metric: MetricResult | None, name: str, unit: str,
                  threshold_text: str) -> DimensionAssessment:
    why = "not calculated" if metric is None else (metric.explanation or "missing input")
    return DimensionAssessment(dim, RiskLabel.INSUFFICIENT_DATA, name, None, unit, threshold_text,
                               f"{DIMENSION_TITLES[dim]} not assessed: {why}.")


def assess_liquidity(metrics: Mapping[str, MetricResult], t: LowerIsWorse) -> DimensionAssessment:
    dim, name, unit = Dimension.LIQUIDITY, "liquidity_coverage", "x"
    text = _lower_text(t, unit)
    m = metrics.get(name)
    if m is None or m.status == MetricStatus.INSUFFICIENT_DATA:
        return _insufficient(dim, m, name, unit, text)
    if m.status == MetricStatus.NOT_MEANINGFUL:
        # The only not-meaningful case: nothing is due within the horizon.
        return DimensionAssessment(dim, RiskLabel.SAFE, name, None, unit, text,
                                   "No borrowings are due within the horizon.")
    assert m.value is not None
    label = label_lower_is_worse(m.value, t)
    return DimensionAssessment(
        dim, label, name, m.value, unit, text,
        f"Available liquidity covers maturities within the horizon {fmt(m.value, unit)}, "
        f"which {_band_words(label)} ({text}).",
    )


def assess_stressed_coverage(
    stress: StressResult | None, scenario: str, t: LowerIsWorse
) -> DimensionAssessment:
    dim, name, unit = Dimension.STRESSED_COVERAGE, "stressed_interest_coverage", "x"
    text = _lower_text(t, unit)
    m = None if stress is None else stress.metrics.get(name)
    if stress is None or m is None or m.status == MetricStatus.INSUFFICIENT_DATA:
        why = (f"no '{scenario}' stress result" if stress is None
               else stress.explanation if m is None else m.explanation)
        return DimensionAssessment(dim, RiskLabel.INSUFFICIENT_DATA, name, None, unit, text,
                                   f"{DIMENSION_TITLES[dim]} not assessed: {why}.")
    if m.status == MetricStatus.NOT_MEANINGFUL:
        ebit = stress.ebit
        if ebit is not None and ebit <= 0:
            # Decided in Phase 7: an operating loss is At risk on its own; the
            # ratio is never used, because with a loss it ranks backwards.
            return DimensionAssessment(
                dim, RiskLabel.AT_RISK, name, None, unit, text,
                f"Operating loss (EBIT {fmt(ebit, 'USD m')}): earnings do not cover any "
                f"interest, before or after the '{scenario}' refinancing scenario.",
            )
        return DimensionAssessment(dim, RiskLabel.SAFE, name, None, unit, text,
                                   "No interest expense after the scenario: nothing to cover.")
    assert m.value is not None
    label = label_lower_is_worse(m.value, t)
    return DimensionAssessment(
        dim, label, name, m.value, unit, text,
        f"After refinancing under the '{scenario}' scenario, EBIT covers interest "
        f"{fmt(m.value, unit)}, which {_band_words(label)} ({text}).",
    )


def assess_leverage(metrics: Mapping[str, MetricResult], t: HigherIsWorse) -> DimensionAssessment:
    dim, name, unit = Dimension.LEVERAGE, "debt_to_ebitda", "x"
    text = _higher_text(t, unit)
    m = metrics.get(name)
    if m is None or m.status == MetricStatus.INSUFFICIENT_DATA:
        return _insufficient(dim, m, name, unit, text)
    if m.status == MetricStatus.NOT_MEANINGFUL:
        # Debt / EBITDA is not meaningful only when EBITDA <= 0.
        return DimensionAssessment(dim, RiskLabel.AT_RISK, name, None, unit, text,
                                   "EBITDA is zero or negative: borrowings cannot be serviced "
                                   "from operating earnings.")
    assert m.value is not None
    label = label_higher_is_worse(m.value, t)
    return DimensionAssessment(
        dim, label, name, m.value, unit, text,
        f"Borrowings are {fmt(m.value, unit)} EBITDA, which {_band_words(label)} ({text}).",
    )


def assess_concentration(
    metrics: Mapping[str, MetricResult], t: HigherIsWorse
) -> DimensionAssessment:
    dim, name, unit = Dimension.CONCENTRATION, "peak_year_share", "%"
    text = _higher_text(t, unit) + " (cannot raise At risk on its own)"
    m = metrics.get(name)
    if m is None or m.status == MetricStatus.INSUFFICIENT_DATA:
        return _insufficient(dim, m, name, unit, text)
    if m.status == MetricStatus.NOT_MEANINGFUL:
        return DimensionAssessment(dim, RiskLabel.SAFE, name, None, unit, text,
                                   "No scheduled debt maturities.")
    assert m.value is not None
    label = label_higher_is_worse(m.value, t)
    where = f" ({m.explanation})" if m.explanation else ""
    return DimensionAssessment(
        dim, label, name, m.value, unit, text,
        f"The largest single year holds {fmt(m.value, unit)} of scheduled maturities{where}, "
        f"which {_band_words(label)}.",
    )


def assess_funding_gap(
    stress: StressResult | None, scenario: str, t: LowerIsWorse, buffer: Decimal
) -> DimensionAssessment:
    dim, name, unit = Dimension.FUNDING_GAP, "liquidity_after_repayment", "USD m"
    text = _lower_text(t, unit) + (f"; after keeping a {fmt(buffer, unit)} cash buffer"
                                   if buffer else "")
    m = None if stress is None else stress.metrics.get(name)
    if stress is None or m is None or m.value is None:
        why = (f"no '{scenario}' stress result" if stress is None
               else stress.explanation if m is None else m.explanation)
        return DimensionAssessment(dim, RiskLabel.INSUFFICIENT_DATA, name, None, unit, text,
                                   f"{DIMENSION_TITLES[dim]} not assessed: {why}.")
    value = m.value - buffer
    label = label_lower_is_worse(value, t)
    share = stress.assumptions.refinance_share * 100
    return DimensionAssessment(
        dim, label, name, value, unit, text,
        f"If lenders refinance only {share:.0f}% of maturities ('{scenario}' scenario), "
        f"liquidity left after repaying the rest is {fmt(value, unit)}, which "
        f"{_band_words(label)}.",
    )


def overall_label(dimensions: Sequence[DimensionAssessment]) -> RiskLabel:
    """Worst-of, except that missing data can never produce Safe or Watch.

    At risk anywhere -> At risk (the evidence is enough, even with gaps).
    Otherwise any Insufficient data -> Insufficient data.
    Otherwise any Watch -> Watch; else Safe.
    """
    labels = {d.label for d in dimensions}
    if not dimensions:
        return RiskLabel.INSUFFICIENT_DATA
    for label in (RiskLabel.AT_RISK, RiskLabel.INSUFFICIENT_DATA, RiskLabel.WATCH):
        if label in labels:
            return label
    return RiskLabel.SAFE


def assess_dimensions(
    metrics: Mapping[str, MetricResult],
    stress_by_scenario: Mapping[str, StressResult],
    config: RiskConfig,
) -> list[DimensionAssessment]:
    return [
        assess_liquidity(metrics, config.liquidity),
        assess_stressed_coverage(stress_by_scenario.get(config.stressed_coverage_scenario),
                                 config.stressed_coverage_scenario, config.stressed_coverage),
        assess_leverage(metrics, config.leverage),
        assess_concentration(metrics, config.concentration),
        assess_funding_gap(stress_by_scenario.get(config.funding_gap_scenario),
                           config.funding_gap_scenario, config.funding_gap,
                           config.minimum_cash_buffer),
    ]
