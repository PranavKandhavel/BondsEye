"""Tests for unit conversion to USD millions (hand-calculated expectations)."""

from datetime import date
from decimal import Decimal

import pytest

from debtwall.models.financial_fact import FinancialFact, Metric, Scale, ValueStatus
from debtwall.normalization.units import UnsupportedCurrencyError, normalize_fact, to_millions


@pytest.mark.parametrize(
    ("value", "scale", "expected_millions"),
    [
        # 2,500,000 dollars / 1,000,000 = 2.5 million
        (Decimal("2500000"), Scale.UNITS, Decimal("2.5")),
        # 1,200,000 thousands = 1,200,000,000 dollars = 1,200 million
        (Decimal("1200000"), Scale.THOUSANDS, Decimal("1200")),
        # already in millions: unchanged
        (Decimal("800"), Scale.MILLIONS, Decimal("800")),
        # 7.5 billion = 7,500 million
        (Decimal("7.5"), Scale.BILLIONS, Decimal("7500")),
        # negative values keep their sign: -50,000 thousands = -50 million
        (Decimal("-50000"), Scale.THOUSANDS, Decimal("-50")),
        # reported zero stays zero
        (Decimal("0"), Scale.THOUSANDS, Decimal("0")),
    ],
)
def test_to_millions(value: Decimal, scale: Scale, expected_millions: Decimal) -> None:
    assert to_millions(value, scale) == expected_millions


def _fact(value: Decimal | None, scale: Scale, currency: str = "USD") -> FinancialFact:
    return FinancialFact(
        company_id="BETA",
        company_name="Beta Air (fictional)",
        metric=Metric.CURRENT_PORTION_LONG_TERM_DEBT,
        period_end=date(2025, 12, 31),
        value=value,
        scale=scale,
        currency=currency,
        status=ValueStatus.REPORTED if value is not None else ValueStatus.MISSING,
        filing_date=date(2026, 3, 2),
        source="test",
    )


def test_normalize_keeps_original_value_and_scale() -> None:
    normalized = normalize_fact(_fact(Decimal("1200000"), Scale.THOUSANDS))
    assert normalized.value_usd_millions == Decimal("1200")
    # Audit trail: the reported figure is untouched.
    assert normalized.fact.value == Decimal("1200000")
    assert normalized.fact.scale == Scale.THOUSANDS
    assert "thousands" in normalized.transformation


def test_missing_value_stays_missing_not_zero() -> None:
    normalized = normalize_fact(_fact(None, Scale.THOUSANDS))
    assert normalized.value_usd_millions is None
    assert "missing" in normalized.transformation


def test_non_usd_is_refused_rather_than_guessed() -> None:
    with pytest.raises(UnsupportedCurrencyError, match="EUR"):
        normalize_fact(_fact(Decimal("100"), Scale.MILLIONS, currency="EUR"))
