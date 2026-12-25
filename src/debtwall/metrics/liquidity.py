"""Liquidity metrics: can the company meet obligations coming due soon?"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from debtwall.metrics.result import (
    MetricResult,
    MetricUnit,
    calculated,
    insufficient_data,
    missing_inputs,
    not_meaningful,
    require_non_negative,
)
from debtwall.models.debt import BUCKET_ORDER, MaturityBucket

MIN_HORIZON_YEARS = 1
MAX_HORIZON_YEARS = 5  # maturity tables only give single years up to year 5


@dataclass(frozen=True)
class FacilityInput:
    """A credit facility with amounts already converted to USD millions."""

    facility_id: str
    committed: bool
    commitment: Decimal
    drawn: Decimal
    letters_of_credit: Decimal
    maturity_date: date


def eligible_cash(cash_and_cash_equivalents: Decimal | None) -> MetricResult:
    """Cash the company can freely use. Restricted cash is excluded by definition."""
    name, unit = "eligible_cash", MetricUnit.USD_MILLIONS
    formula = "cash and cash equivalents (restricted cash excluded)"
    inputs = {"cash_and_cash_equivalents": cash_and_cash_equivalents}
    if cash_and_cash_equivalents is None:
        return insufficient_data(name, unit, formula, inputs)
    require_non_negative(cash_and_cash_equivalents=cash_and_cash_equivalents)
    return calculated(name, cash_and_cash_equivalents, unit, formula, inputs)


def committed_facility_headroom(
    facilities: Sequence[FacilityInput] | None,
    horizon_end: date,
    include_expiring_within_horizon: bool = False,
) -> MetricResult:
    """Undrawn capacity on committed facilities still available at horizon_end.

    `facilities=None` means facility data was not collected (insufficient data).
    An empty list means the company is known to have no facilities (zero).
    """
    name, unit = "committed_facility_headroom", MetricUnit.USD_MILLIONS
    formula = "sum of (commitment - drawn - letters of credit) for eligible committed facilities"
    if facilities is None:
        return insufficient_data(name, unit, formula, {"facilities": None})

    headroom = Decimal(0)
    warnings: list[str] = []
    for facility in facilities:
        if not facility.committed:
            warnings.append(f"{facility.facility_id} excluded: not committed")
            continue
        # A line that expires before the horizon ends cannot be relied on to
        # repay debt due within the horizon (conservative default).
        if facility.maturity_date <= horizon_end and not include_expiring_within_horizon:
            warnings.append(
                f"{facility.facility_id} excluded: expires {facility.maturity_date}, "
                f"within horizon ending {horizon_end}"
            )
            continue
        headroom += facility.commitment - facility.drawn - facility.letters_of_credit

    return calculated(
        name, headroom, unit, formula, {"headroom": headroom}, warnings=tuple(warnings)
    )


def available_liquidity(
    eligible_cash_value: Decimal | None, facility_headroom: Decimal | None
) -> MetricResult:
    name, unit = "available_liquidity", MetricUnit.USD_MILLIONS
    formula = "eligible cash + committed facility headroom"
    inputs = {"eligible_cash": eligible_cash_value, "committed_facility_headroom": facility_headroom}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert eligible_cash_value is not None and facility_headroom is not None
    return calculated(name, eligible_cash_value + facility_headroom, unit, formula, inputs)


def maturities_within_horizon(
    maturity_schedule: Mapping[MaturityBucket, Decimal | None] | None,
    short_term_borrowings: Decimal | None,
    horizon_years: int = 1,
) -> MetricResult:
    """Borrowings due within the horizon: maturity buckets 1..N + short-term borrowings."""
    if not MIN_HORIZON_YEARS <= horizon_years <= MAX_HORIZON_YEARS:
        raise ValueError(
            f"horizon_years must be between {MIN_HORIZON_YEARS} and {MAX_HORIZON_YEARS}"
        )
    name, unit = "maturities_within_horizon", MetricUnit.USD_MILLIONS
    formula = f"long-term debt maturities in years 1..{horizon_years} + short-term borrowings"
    buckets = BUCKET_ORDER[:horizon_years]

    inputs: dict[str, Decimal | None] = {}
    for bucket in buckets:
        inputs[f"maturity_{bucket}"] = None if maturity_schedule is None else maturity_schedule.get(bucket)
    inputs["short_term_borrowings"] = short_term_borrowings

    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    require_non_negative(**inputs)
    total = sum((v for v in inputs.values() if v is not None), Decimal(0))
    return calculated(name, total, unit, formula, inputs, explanation=f"horizon: {horizon_years} year(s)")


def _coverage(
    name: str, numerator_name: str, numerator: Decimal | None, maturities: Decimal | None
) -> MetricResult:
    unit = MetricUnit.TIMES
    formula = f"{numerator_name} / maturities within horizon"
    inputs = {numerator_name: numerator, "maturities_within_horizon": maturities}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert numerator is not None and maturities is not None
    require_non_negative(**inputs)
    if maturities == 0:
        # Infinite coverage is not a useful number: report it as not meaningful.
        return not_meaningful(name, unit, formula, inputs, "no borrowings due within the horizon")
    warnings = ()
    if numerator < maturities:
        warnings = (f"{numerator_name} does not cover maturities within the horizon",)
    return calculated(name, numerator / maturities, unit, formula, inputs, warnings=warnings)


def cash_coverage(eligible_cash_value: Decimal | None, maturities: Decimal | None) -> MetricResult:
    """How many times eligible cash covers borrowings due within the horizon."""
    return _coverage("cash_coverage", "eligible_cash", eligible_cash_value, maturities)


def liquidity_coverage(
    available_liquidity_value: Decimal | None, maturities: Decimal | None
) -> MetricResult:
    """How many times cash plus committed facility headroom covers near-term maturities."""
    return _coverage(
        "liquidity_coverage", "available_liquidity", available_liquidity_value, maturities
    )


def current_ratio(
    total_current_assets: Decimal | None, total_current_liabilities: Decimal | None
) -> MetricResult:
    """Current assets / current liabilities. Airlines often sit below 1 because
    prepaid tickets (air traffic liability) inflate current liabilities."""
    name, unit = "current_ratio", MetricUnit.TIMES
    formula = "total current assets / total current liabilities"
    inputs = {
        "total_current_assets": total_current_assets,
        "total_current_liabilities": total_current_liabilities,
    }
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert total_current_assets is not None and total_current_liabilities is not None
    require_non_negative(**inputs)
    if total_current_liabilities == 0:
        return not_meaningful(name, unit, formula, inputs, "no current liabilities")
    return calculated(
        name, total_current_assets / total_current_liabilities, unit, formula, inputs
    )
