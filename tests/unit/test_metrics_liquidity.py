"""Liquidity metrics: hand-calculated expectations (USD millions)."""

from datetime import date
from decimal import Decimal as D

import pytest

from debtwall.metrics.liquidity import (
    FacilityInput,
    available_liquidity,
    cash_coverage,
    committed_facility_headroom,
    current_ratio,
    eligible_cash,
    liquidity_coverage,
    maturities_within_horizon,
)
from debtwall.metrics.result import MetricStatus
from debtwall.models.debt import MaturityBucket as B

HORIZON_END = date(2026, 12, 31)
ALPHA_SCHEDULE = {
    B.YEAR_1: D(800), B.YEAR_2: D(1100), B.YEAR_3: D(900),
    B.YEAR_4: D(1200), B.YEAR_5: D(1000), B.THEREAFTER: D(2600),
}


def r2(value: D | None) -> D:
    assert value is not None
    return value.quantize(D("0.01"))


def facility(**overrides) -> FacilityInput:
    fields = dict(
        facility_id="RCF", committed=True, commitment=D(1500), drawn=D(0),
        letters_of_credit=D(0), maturity_date=date(2028, 10, 31),
    )
    fields.update(overrides)
    return FacilityInput(**fields)


# --- Eligible cash ---


def test_eligible_cash_is_unrestricted_cash() -> None:
    result = eligible_cash(D(1300))
    assert result.value == D(1300)
    assert "restricted cash excluded" in result.formula


def test_eligible_cash_missing_is_insufficient_not_zero() -> None:
    result = eligible_cash(None)
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert result.value is None


# --- Facility headroom ---


def test_headroom_alpha() -> None:
    # 1,500 - 0 - 0 = 1,500
    assert committed_facility_headroom([facility()], HORIZON_END).value == D(1500)


def test_headroom_subtracts_drawn_and_letters_of_credit() -> None:
    # Beta's revolver if it did not expire: 300 - 100 - 150 = 50
    beta = facility(commitment=D(300), drawn=D(100), letters_of_credit=D(150))
    assert committed_facility_headroom([beta], HORIZON_END).value == D(50)


def test_facility_expiring_within_horizon_excluded_by_default() -> None:
    beta = facility(
        facility_id="BRCF", commitment=D(300), drawn=D(100), letters_of_credit=D(150),
        maturity_date=date(2026, 11, 30),
    )
    result = committed_facility_headroom([beta], HORIZON_END)
    assert result.value == D(0)
    assert "BRCF excluded: expires 2026-11-30" in result.warnings[0]
    included = committed_facility_headroom([beta], HORIZON_END, include_expiring_within_horizon=True)
    assert included.value == D(50)


def test_facility_expiring_exactly_at_horizon_end_is_excluded() -> None:
    # Expiring on the horizon end date is still "within" the horizon.
    result = committed_facility_headroom([facility(maturity_date=HORIZON_END)], HORIZON_END)
    assert result.value == D(0)


def test_uncommitted_facility_always_excluded() -> None:
    result = committed_facility_headroom(
        [facility(committed=False)], HORIZON_END, include_expiring_within_horizon=True
    )
    assert result.value == D(0)
    assert "not committed" in result.warnings[0]


def test_no_facilities_known_is_zero_but_not_collected_is_insufficient() -> None:
    assert committed_facility_headroom([], HORIZON_END).value == D(0)
    assert committed_facility_headroom(None, HORIZON_END).status == MetricStatus.INSUFFICIENT_DATA


# --- Available liquidity ---


def test_available_liquidity_alpha() -> None:
    # 1,300 + 1,500 = 2,800
    assert available_liquidity(D(1300), D(1500)).value == D(2800)


def test_available_liquidity_missing_input() -> None:
    result = available_liquidity(D(1300), None)
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert "committed_facility_headroom" in result.explanation


# --- Maturities within horizon ---


def test_maturities_12_months_alpha() -> None:
    # year 1 800 + short-term borrowings 0 = 800
    assert maturities_within_horizon(ALPHA_SCHEDULE, D(0), 1).value == D(800)


def test_maturities_12_months_beta_includes_short_term_borrowings() -> None:
    beta = {**ALPHA_SCHEDULE, B.YEAR_1: D(1200)}
    # 1,200 + 100 = 1,300
    assert maturities_within_horizon(beta, D(100), 1).value == D(1300)


def test_maturities_three_year_horizon() -> None:
    # 800 + 1,100 + 900 + 0 = 2,800
    result = maturities_within_horizon(ALPHA_SCHEDULE, D(0), 3)
    assert result.value == D(2800)
    assert "years 1..3" in result.formula


def test_missing_bucket_outside_horizon_does_not_matter() -> None:
    partial = {**ALPHA_SCHEDULE, B.YEAR_4: None}
    assert maturities_within_horizon(partial, D(0), 1).value == D(800)


def test_missing_bucket_inside_horizon_is_insufficient() -> None:
    partial = {**ALPHA_SCHEDULE, B.YEAR_2: None}
    result = maturities_within_horizon(partial, D(0), 2)
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert "maturity_year_2" in result.explanation


def test_no_schedule_is_insufficient() -> None:
    assert maturities_within_horizon(None, D(0), 1).status == MetricStatus.INSUFFICIENT_DATA


@pytest.mark.parametrize("horizon", [0, 6])
def test_horizon_out_of_range_is_rejected(horizon: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 5"):
        maturities_within_horizon(ALPHA_SCHEDULE, D(0), horizon)


# --- Coverage of near-term maturities ---


def test_cash_coverage_alpha() -> None:
    # 1,300 / 800 = 1.625
    result = cash_coverage(D(1300), D(800))
    assert result.value == D("1.625")
    assert result.warnings == ()


def test_cash_coverage_beta_below_one_warns() -> None:
    # 400 / 1,300 = 0.3077 -> 0.31
    result = cash_coverage(D(400), D(1300))
    assert r2(result.value) == D("0.31")
    assert "does not cover" in result.warnings[0]


def test_liquidity_coverage_alpha() -> None:
    # 2,800 / 800 = 3.5
    assert liquidity_coverage(D(2800), D(800)).value == D("3.5")


def test_coverage_exactly_one_does_not_warn() -> None:
    assert cash_coverage(D(800), D(800)).warnings == ()


def test_nothing_due_is_not_meaningful() -> None:
    result = cash_coverage(D(1300), D(0))
    assert result.status == MetricStatus.NOT_MEANINGFUL
    assert result.value is None


def test_coverage_with_missing_maturities_is_insufficient() -> None:
    assert cash_coverage(D(1300), None).status == MetricStatus.INSUFFICIENT_DATA


def test_negative_cash_is_rejected() -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        cash_coverage(D(-1), D(800))


# --- Current ratio ---


def test_current_ratio_alpha() -> None:
    # 2,500 / 4,300 = 0.5814 -> 0.58
    assert r2(current_ratio(D(2500), D(4300)).value) == D("0.58")


def test_current_ratio_zero_liabilities_not_meaningful() -> None:
    assert current_ratio(D(2500), D(0)).status == MetricStatus.NOT_MEANINGFUL
