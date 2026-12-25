"""Tests for FinancialFact validation rules."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from debtwall.models.financial_fact import FinancialFact, Metric, Scale, ValueStatus

FY_START = date(2025, 1, 1)
FY_END = date(2025, 12, 31)


def make_fact(**overrides: Any) -> FinancialFact:
    """A valid balance-sheet fact; override fields to test each rule."""
    fields: dict[str, Any] = {
        "company_id": "ALPHA",
        "company_name": "Alpha Air (fictional)",
        "metric": Metric.CASH_AND_CASH_EQUIVALENTS,
        "period_start": None,
        "period_end": FY_END,
        "value": Decimal("1300"),
        "scale": Scale.MILLIONS,
        "currency": "USD",
        "status": ValueStatus.REPORTED,
        "filing_date": date(2026, 2, 12),
        "source": "test",
    }
    fields.update(overrides)
    return FinancialFact(**fields)


def test_valid_balance_sheet_fact() -> None:
    fact = make_fact()
    assert fact.value == Decimal("1300")


def test_valid_duration_fact() -> None:
    fact = make_fact(metric=Metric.REVENUE, period_start=FY_START, value=Decimal("10000"))
    assert fact.period_start == FY_START


# --- Stock vs flow (instant vs duration) ---


def test_balance_sheet_item_rejects_period_start() -> None:
    with pytest.raises(ValidationError, match="instant"):
        make_fact(period_start=FY_START)


def test_flow_item_requires_period_start() -> None:
    with pytest.raises(ValidationError, match="period_start is required"):
        make_fact(metric=Metric.REVENUE, period_start=None)


def test_period_end_must_follow_period_start() -> None:
    with pytest.raises(ValidationError, match="after period_start"):
        make_fact(metric=Metric.REVENUE, period_start=FY_END, period_end=FY_START)


# --- Filing date vs fiscal period date ---


def test_filing_date_before_period_end_is_rejected() -> None:
    with pytest.raises(ValidationError, match="filing_date"):
        make_fact(filing_date=date(2025, 11, 1))


def test_filing_on_period_end_is_allowed() -> None:
    assert make_fact(filing_date=FY_END).filing_date == FY_END


# --- Missing vs zero ---


def test_reported_zero_is_valid_and_distinct_from_missing() -> None:
    zero = make_fact(metric=Metric.SHORT_TERM_BORROWINGS, value=Decimal("0"))
    missing = make_fact(metric=Metric.SHORT_TERM_BORROWINGS, value=None, status=ValueStatus.MISSING)
    assert zero.value == Decimal("0")
    assert missing.value is None


def test_reported_status_requires_a_value() -> None:
    with pytest.raises(ValidationError, match="no value"):
        make_fact(value=None, status=ValueStatus.REPORTED)


@pytest.mark.parametrize("status", [ValueStatus.MISSING, ValueStatus.NOT_DISCLOSED])
def test_unreported_status_must_not_carry_a_value(status: ValueStatus) -> None:
    with pytest.raises(ValidationError, match="a value was given"):
        make_fact(value=Decimal("5"), status=status)


# --- Sign convention ---


def test_negative_operating_income_is_allowed() -> None:
    # Loss-making airlines have negative EBIT; that is real, not an error.
    fact = make_fact(metric=Metric.OPERATING_INCOME, period_start=FY_START, value=Decimal("-50"))
    assert fact.value == Decimal("-50")


def test_negative_equity_is_allowed() -> None:
    assert make_fact(metric=Metric.TOTAL_EQUITY, value=Decimal("-200")).value == Decimal("-200")


@pytest.mark.parametrize(
    ("metric", "period_start"),
    [
        (Metric.CAPITAL_EXPENDITURE, FY_START),
        (Metric.INTEREST_EXPENSE, FY_START),
        (Metric.CASH_AND_CASH_EQUIVALENTS, None),
        (Metric.LONG_TERM_DEBT, None),
    ],
)
def test_positive_magnitude_metrics_reject_negatives(metric: Metric, period_start: date | None) -> None:
    with pytest.raises(ValidationError, match="positive magnitude"):
        make_fact(metric=metric, period_start=period_start, value=Decimal("-1"))


# --- Currency, unit and metric vocabulary ---


@pytest.mark.parametrize("currency", ["usd", "US", "DOLLARS", "U$D"])
def test_malformed_currency_is_rejected(currency: str) -> None:
    with pytest.raises(ValidationError, match="currency"):
        make_fact(currency=currency)


def test_non_usd_currency_is_a_valid_fact() -> None:
    # Validity and convertibility are separate: see normalization tests.
    assert make_fact(currency="EUR").currency == "EUR"


def test_unknown_scale_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_fact(scale="hundreds")


def test_unknown_metric_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_fact(metric="ebitda_adjusted_by_management")


def test_float_noise_is_avoided_with_decimal() -> None:
    # Decimal("0.1") + Decimal("0.2") is exactly 0.3; float 0.1 + 0.2 is not.
    fact = make_fact(value=Decimal("0.1") + Decimal("0.2"))
    assert fact.value == Decimal("0.3")
