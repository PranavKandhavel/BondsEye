"""The MetricResult returned by every metric function.

A metric never returns a bare number. It returns the value *and* whether it
could be calculated, the formula, the inputs used and any warnings, so every
figure shown later can be explained and audited.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum


class MetricStatus(StrEnum):
    CALCULATED = "calculated"
    # Inputs exist but the ratio has no sensible meaning (e.g. zero or negative
    # EBITDA in Debt/EBITDA, or nothing due in a coverage ratio).
    NOT_MEANINGFUL = "not_meaningful"
    # At least one required input is missing. Never treated as zero.
    INSUFFICIENT_DATA = "insufficient_data"


class MetricUnit(StrEnum):
    TIMES = "x"
    PERCENT = "%"  # stored as a percentage number: 10.5 means 10.5%
    USD_MILLIONS = "USD millions"


@dataclass(frozen=True)
class MetricResult:
    name: str
    value: Decimal | None
    status: MetricStatus
    unit: MetricUnit
    formula: str
    inputs: Mapping[str, Decimal | None]
    # Why it was not calculated, or useful context (e.g. "peak in year_4").
    explanation: str = ""
    # Conditions an analyst should notice even though a value was calculated.
    warnings: tuple[str, ...] = field(default_factory=tuple)


def missing_inputs(inputs: Mapping[str, Decimal | None]) -> list[str]:
    return [name for name, value in inputs.items() if value is None]


def insufficient_data(
    name: str, unit: MetricUnit, formula: str, inputs: Mapping[str, Decimal | None]
) -> MetricResult:
    missing = ", ".join(missing_inputs(inputs))
    return MetricResult(
        name=name,
        value=None,
        status=MetricStatus.INSUFFICIENT_DATA,
        unit=unit,
        formula=formula,
        inputs=dict(inputs),
        explanation=f"missing input: {missing}",
    )


def not_meaningful(
    name: str, unit: MetricUnit, formula: str, inputs: Mapping[str, Decimal | None], reason: str
) -> MetricResult:
    return MetricResult(
        name=name,
        value=None,
        status=MetricStatus.NOT_MEANINGFUL,
        unit=unit,
        formula=formula,
        inputs=dict(inputs),
        explanation=reason,
    )


def calculated(
    name: str,
    value: Decimal,
    unit: MetricUnit,
    formula: str,
    inputs: Mapping[str, Decimal | None],
    explanation: str = "",
    warnings: tuple[str, ...] = (),
) -> MetricResult:
    return MetricResult(
        name=name,
        value=value,
        status=MetricStatus.CALCULATED,
        unit=unit,
        formula=formula,
        inputs=dict(inputs),
        explanation=explanation,
        warnings=warnings,
    )


def require_non_negative(**values: Decimal | None) -> None:
    """Enforce the sign convention: costs and balances are positive magnitudes.

    A negative value here is a programming or data error, not a financial
    condition, so it raises instead of producing a misleading ratio.
    """
    for name, value in values.items():
        if value is not None and value < 0:
            raise ValueError(f"{name} must not be negative (got {value})")
