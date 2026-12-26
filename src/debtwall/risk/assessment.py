"""Company assessment: three separate views, plus a ranked review list.

1. Financial risk: the screening label and its drivers (rules.py).
2. Refinancing need: HOW MUCH must be refinanced soon. A size, not a risk.
3. Relationship priority: for a bank, combines 1 and 2. A large need at a
   company without an At-risk flag may be a lending conversation; the same
   need at an At-risk company is a credit-review case first.

Need is not suitability: a company that needs money most may be the one a
lender should be most careful with. None of these is a lending decision.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from debtwall.metrics.result import MetricResult
from debtwall.risk.config import RiskConfig
from debtwall.risk.rules import (
    DIMENSION_TITLES,
    DimensionAssessment,
    RiskLabel,
    assess_dimensions,
    fmt,
    overall_label,
)
from debtwall.stress_testing.engine import StressResult

DISCLAIMER = (
    "Screening output from configurable rules. Not a credit rating, an investment "
    "recommendation, a lending decision or a prediction of default."
)
SEVERITY = {RiskLabel.AT_RISK: 0, RiskLabel.INSUFFICIENT_DATA: 1, RiskLabel.WATCH: 2,
            RiskLabel.SAFE: 3}


class NeedBand(StrEnum):
    LARGE = "Large"
    SMALL = "Small"
    UNKNOWN = "Unknown"


class Priority(StrEnum):
    DISCUSS_REFINANCING = "Discuss refinancing"   # large need, no At-risk flag
    CREDIT_REVIEW_FIRST = "Credit review first"   # large need, At risk
    COMPLETE_DATA_FIRST = "Complete data first"   # need or risk unknown
    MONITOR = "Monitor"                           # small need


@dataclass(frozen=True)
class RefinancingNeed:
    maturities_within_horizon: Decimal | None  # USD m
    share_of_available_liquidity: Decimal | None  # %
    band: NeedBand
    explanation: str


@dataclass(frozen=True)
class CompanyAssessment:
    company_id: str
    as_of_date: date
    label: RiskLabel
    summary: str
    dimensions: tuple[DimensionAssessment, ...]
    need: RefinancingNeed
    priority: Priority
    priority_reason: str
    disclaimer: str = DISCLAIMER

    @property
    def flagged(self) -> tuple[DimensionAssessment, ...]:
        return tuple(d for d in self.dimensions
                     if d.label in (RiskLabel.AT_RISK, RiskLabel.WATCH))


def refinancing_need(metrics: Mapping[str, MetricResult], config: RiskConfig) -> RefinancingNeed:
    due = metrics.get("maturities_within_horizon")
    liquidity = metrics.get("available_liquidity")
    if due is None or due.value is None:
        return RefinancingNeed(None, None, NeedBand.UNKNOWN,
                               "Borrowings due within the horizon are not known.")
    share = None
    if liquidity is not None and liquidity.value is not None and liquidity.value > 0:
        share = due.value / liquidity.value * 100
    band = NeedBand.LARGE if due.value >= config.large_need else NeedBand.SMALL
    share_text = "" if share is None else f", {fmt(share, '%')} of available liquidity"
    return RefinancingNeed(
        due.value, share, band,
        f"{fmt(due.value, 'USD m')} due within the horizon{share_text} "
        f"({band.value.lower()}: threshold {fmt(config.large_need, 'USD m')}).",
    )


def relationship_priority(label: RiskLabel, need: RefinancingNeed) -> tuple[Priority, str]:
    if need.band == NeedBand.UNKNOWN or label == RiskLabel.INSUFFICIENT_DATA:
        return Priority.COMPLETE_DATA_FIRST, "Need or risk could not be assessed."
    if need.band == NeedBand.SMALL:
        return Priority.MONITOR, "Little debt falls due within the horizon."
    if label == RiskLabel.AT_RISK:
        return (Priority.CREDIT_REVIEW_FIRST,
                "Large refinancing need at a company with an At-risk flag: assess credit "
                "quality before any lending discussion.")
    return (Priority.DISCUSS_REFINANCING,
            "Large refinancing need and no At-risk flag: a possible financing conversation, "
            "subject to full credit analysis.")


def summary_sentence(label: RiskLabel, dimensions: Sequence[DimensionAssessment]) -> str:
    """'<Label>: <flagged drivers>; <reassuring drivers>.' in plain words."""
    flagged = [d for d in dimensions if d.label in (RiskLabel.AT_RISK, RiskLabel.WATCH)]
    missing = [d for d in dimensions if d.label == RiskLabel.INSUFFICIENT_DATA]
    clear = [d for d in dimensions if d.label == RiskLabel.SAFE]
    flagged.sort(key=lambda d: SEVERITY[d.label])
    parts = [f"{d.driver}" for d in flagged]
    if missing:
        parts.append("Not assessed: " + ", ".join(DIMENSION_TITLES[d.dimension].lower()
                                                  for d in missing) + ".")
    if clear:
        parts.append("No flag on: " + ", ".join(DIMENSION_TITLES[d.dimension].lower()
                                                for d in clear) + ".")
    return f"{label.value} — " + " ".join(parts)


def assess_company(
    company_id: str,
    as_of_date: date,
    metrics: Mapping[str, MetricResult],
    stress_by_scenario: Mapping[str, StressResult],
    config: RiskConfig,
) -> CompanyAssessment:
    dimensions = assess_dimensions(metrics, stress_by_scenario, config)
    label = overall_label(dimensions)
    need = refinancing_need(metrics, config)
    priority, reason = relationship_priority(label, need)
    return CompanyAssessment(company_id, as_of_date, label, summary_sentence(label, dimensions),
                             tuple(dimensions), need, priority, reason)


def ranked_review_list(assessments: Sequence[CompanyAssessment]) -> list[CompanyAssessment]:
    """Most urgent first: label severity, then number of At-risk and Watch flags,
    then larger refinancing need, then company id (so the order is reproducible)."""
    def key(a: CompanyAssessment) -> tuple:
        at_risk = sum(d.label == RiskLabel.AT_RISK for d in a.dimensions)
        watch = sum(d.label == RiskLabel.WATCH for d in a.dimensions)
        need = a.need.maturities_within_horizon or Decimal(0)
        return (SEVERITY[a.label], -at_risk, -watch, -need, a.company_id)
    return sorted(assessments, key=key)

