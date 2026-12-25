"""Maturity concentration: how "wall-shaped" is the debt schedule?"""

from collections.abc import Mapping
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

HUNDRED = Decimal(100)
SINGLE_YEAR_BUCKETS = BUCKET_ORDER[:5]  # "thereafter" spans many years


def _schedule_inputs(
    schedule: Mapping[MaturityBucket, Decimal | None] | None,
) -> dict[str, Decimal | None]:
    return {
        f"maturity_{bucket}": None if schedule is None else schedule.get(bucket)
        for bucket in BUCKET_ORDER
    }


def near_term_maturity_share(
    schedule: Mapping[MaturityBucket, Decimal | None] | None,
) -> MetricResult:
    """Year-1 maturities as a percentage of all scheduled maturities (face)."""
    name, unit = "near_term_maturity_share", MetricUnit.PERCENT
    formula = "year-1 maturities / total scheduled maturities x 100"
    inputs = _schedule_inputs(schedule)
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    require_non_negative(**inputs)
    total = sum((v for v in inputs.values() if v is not None), Decimal(0))
    if total == 0:
        return not_meaningful(name, unit, formula, inputs, "no scheduled debt maturities")
    year_one = inputs[f"maturity_{MaturityBucket.YEAR_1}"]
    assert year_one is not None
    return calculated(name, year_one / total * HUNDRED, unit, formula, inputs)


def peak_year_share(
    schedule: Mapping[MaturityBucket, Decimal | None] | None,
) -> MetricResult:
    """Largest single year (years 1-5) as a percentage of all scheduled maturities.

    "Thereafter" is excluded from the peak because it covers many years.
    """
    name, unit = "peak_year_share", MetricUnit.PERCENT
    formula = "largest of years 1-5 maturities / total scheduled maturities x 100"
    inputs = _schedule_inputs(schedule)
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    require_non_negative(**inputs)
    total = sum((v for v in inputs.values() if v is not None), Decimal(0))
    if total == 0:
        return not_meaningful(name, unit, formula, inputs, "no scheduled debt maturities")

    # On a tie, the earliest year is reported: a nearer wall is the bigger concern.
    peak_bucket = max(
        SINGLE_YEAR_BUCKETS, key=lambda b: (inputs[f"maturity_{b}"], -BUCKET_ORDER.index(b))
    )
    peak = inputs[f"maturity_{peak_bucket}"]
    assert peak is not None
    return calculated(
        name, peak / total * HUNDRED, unit, formula, inputs, explanation=f"peak in {peak_bucket}"
    )
