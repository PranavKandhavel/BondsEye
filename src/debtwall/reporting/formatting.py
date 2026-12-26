"""Display formatting shared by the dashboard and the reports.

Rounding happens only here, for display, half up (1.625 -> 1.63). Calculations
upstream keep full Decimal precision.
"""

from decimal import ROUND_HALF_UP, Decimal

from debtwall.metrics.result import MetricResult, MetricUnit
from debtwall.risk.rules import RiskLabel

# Icon + text always accompany status colour: colour never carries meaning alone.
LABEL_ICON = {
    RiskLabel.SAFE: "✓",
    RiskLabel.WATCH: "⚠",
    RiskLabel.AT_RISK: "✕",
    RiskLabel.INSUFFICIENT_DATA: "?",
}
LABEL_COLOUR = {  # reserved status palette (never reused for data series)
    RiskLabel.SAFE: "#0aac23",
    RiskLabel.WATCH: "#fbb315",
    RiskLabel.AT_RISK: "#dc3c3d",
    RiskLabel.INSUFFICIENT_DATA: "#8a8a8a",
}
LABEL_TEXT_ON_COLOUR = {
    RiskLabel.SAFE: "#ffffff",
    RiskLabel.WATCH: "#0b0b0b",
    RiskLabel.AT_RISK: "#ffffff",
    RiskLabel.INSUFFICIENT_DATA: "#ffffff",
}


def badge_text(label: RiskLabel) -> str:
    return f"{LABEL_ICON[label]} {label.value}"


def money(value: Decimal | None, decimals: int = 0) -> str:
    """USD millions with thousands separators; None -> an em dash, never 0."""
    if value is None:
        return "—"
    q = Decimal(1).scaleb(-decimals)
    return f"{value.quantize(q, ROUND_HALF_UP):,}"


def times(value: Decimal | None) -> str:
    return "—" if value is None else f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP)}x"


def percent(value: Decimal | None, decimals: int = 1) -> str:
    if value is None:
        return "—"
    return f"{value.quantize(Decimal(1).scaleb(-decimals), ROUND_HALF_UP)}%"


def metric_value(result: MetricResult) -> str:
    """A metric's value, or its status in words (never a fake number)."""
    if result.value is None:
        return result.status.replace("_", " ")
    if result.unit == MetricUnit.TIMES:
        return times(result.value)
    if result.unit == MetricUnit.PERCENT:
        return percent(result.value)
    return money(result.value)
