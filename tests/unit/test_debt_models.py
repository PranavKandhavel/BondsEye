"""Tests for debt, lease and credit-facility models."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from debtwall.models.debt import (
    CreditFacility,
    DebtInstrument,
    DebtMaturityEntry,
    LeaseMaturityEntry,
    MaturityBucket,
    add_years,
    bucket_for_date,
)

AS_OF = date(2025, 12, 31)

BASE: dict[str, Any] = {
    "company_id": "TEST",
    "as_of_date": AS_OF,
    "scale": "millions",
    "currency": "USD",
    "filing_date": date(2026, 2, 1),
    "source": "test",
}


# --- Maturity buckets ---


@pytest.mark.parametrize(
    ("payment_date", "expected"),
    [
        (date(2026, 1, 1), MaturityBucket.YEAR_1),      # first day after balance sheet date
        (date(2026, 12, 31), MaturityBucket.YEAR_1),    # boundary: exactly 1 year -> year 1
        (date(2027, 1, 1), MaturityBucket.YEAR_2),      # one day later -> year 2
        (date(2030, 12, 31), MaturityBucket.YEAR_5),
        (date(2031, 1, 1), MaturityBucket.THEREAFTER),
    ],
)
def test_bucket_for_date(payment_date: date, expected: MaturityBucket) -> None:
    assert bucket_for_date(AS_OF, payment_date) == expected


def test_bucket_for_non_calendar_fiscal_year() -> None:
    # Fiscal year ending 30 June 2025: year 1 runs to 30 June 2026.
    assert bucket_for_date(date(2025, 6, 30), date(2026, 6, 30)) == MaturityBucket.YEAR_1
    assert bucket_for_date(date(2025, 6, 30), date(2026, 7, 1)) == MaturityBucket.YEAR_2


def test_payment_on_or_before_as_of_date_is_rejected() -> None:
    with pytest.raises(ValueError, match="after the as-of"):
        bucket_for_date(AS_OF, AS_OF)


def test_add_years_handles_leap_day() -> None:
    assert add_years(date(2024, 2, 29), 1) == date(2025, 2, 28)
    assert add_years(date(2024, 2, 29), 4) == date(2028, 2, 29)


# --- Maturity entries and leases: zero vs missing ---


def test_maturity_entry_missing_is_not_zero() -> None:
    missing = DebtMaturityEntry(**BASE, bucket="year_1", principal=None, status="missing")
    zero = DebtMaturityEntry(**BASE, bucket="year_2", principal=Decimal("0"), status="reported")
    assert missing.principal is None
    assert zero.principal == Decimal("0")


def test_maturity_entry_rejects_negative_principal() -> None:
    with pytest.raises(ValidationError, match="negative"):
        DebtMaturityEntry(**BASE, bucket="year_1", principal=Decimal("-1"), status="reported")


def test_filing_before_balance_sheet_date_is_rejected() -> None:
    with pytest.raises(ValidationError, match="filing_date"):
        DebtMaturityEntry(
            **{**BASE, "filing_date": date(2025, 12, 1)},
            bucket="year_1",
            principal=Decimal("1"),
            status="reported",
        )


def test_lease_entry_requires_value_when_reported() -> None:
    with pytest.raises(ValidationError, match="no value"):
        LeaseMaturityEntry(
            **BASE, lease_type="operating", bucket="year_1", undiscounted_payment=None,
            status="reported",
        )


# --- Debt instruments ---


def make_instrument(**overrides: Any) -> DebtInstrument:
    """A valid 500 bullet bond, fixed 5%, maturing in year 4 (2029)."""
    fields: dict[str, Any] = {
        **BASE,
        "instrument_id": "X1",
        "name": "5% notes due 2029",
        "instrument_type": "bond",
        "security": "unsecured",
        "rate_type": "fixed",
        "fixed_rate_percent": Decimal("5"),
        "repayment_type": "bullet",
        "maturity_date": date(2029, 6, 1),
        "principal_outstanding": Decimal("500"),
        "repayment_year_1": 0,
        "repayment_year_2": 0,
        "repayment_year_3": 0,
        "repayment_year_4": 500,
        "repayment_year_5": 0,
        "repayment_thereafter": 0,
    }
    fields.update(overrides)
    return DebtInstrument(**fields)


def test_valid_bullet_bond() -> None:
    bond = make_instrument()
    assert bond.repayments[MaturityBucket.YEAR_4] == Decimal("500")


def test_valid_amortizing_floating_loan() -> None:
    # 1,000 repaid 200 a year, final payment in year 5 (2030)
    loan = make_instrument(
        rate_type="floating", fixed_rate_percent=None, benchmark="SOFR",
        margin_percent=Decimal("3"), repayment_type="amortizing",
        maturity_date=date(2030, 12, 1), principal_outstanding=Decimal("1000"),
        repayment_year_1=200, repayment_year_2=200, repayment_year_3=200,
        repayment_year_4=200, repayment_year_5=200,
    )
    assert sum(loan.repayments.values()) == Decimal("1000")


def test_repayments_must_sum_to_principal() -> None:
    with pytest.raises(ValidationError, match="sum to 400"):
        make_instrument(repayment_year_4=400)


def test_final_repayment_must_match_maturity_bucket() -> None:
    # Matures in 2029 (year 4) but schedule says year 5.
    with pytest.raises(ValidationError, match="maturity_date falls in year_4"):
        make_instrument(repayment_year_4=0, repayment_year_5=500)


def test_bullet_cannot_have_instalments() -> None:
    with pytest.raises(ValidationError, match="single bucket"):
        make_instrument(repayment_year_3=100, repayment_year_4=400)


def test_fixed_rate_requires_rate() -> None:
    with pytest.raises(ValidationError, match="fixed_rate_percent"):
        make_instrument(fixed_rate_percent=None)


def test_fixed_rate_rejects_benchmark() -> None:
    with pytest.raises(ValidationError, match="must not have a benchmark"):
        make_instrument(benchmark="SOFR")


def test_floating_rate_requires_benchmark_and_margin() -> None:
    with pytest.raises(ValidationError, match="benchmark and margin"):
        make_instrument(rate_type="floating", fixed_rate_percent=None, benchmark="SOFR")


def test_unknown_terms_are_allowed_without_rates() -> None:
    # If a filing does not disclose terms, we record UNKNOWN instead of guessing.
    bond = make_instrument(rate_type="unknown", fixed_rate_percent=None, security="unknown")
    assert bond.fixed_rate_percent is None


def test_rate_in_percent_cannot_be_100_or_more() -> None:
    # Guards against entering 5% as 500 or as a basis-point figure.
    with pytest.raises(ValidationError):
        make_instrument(fixed_rate_percent=Decimal("500"))


def test_matured_instrument_is_rejected() -> None:
    with pytest.raises(ValueError, match="after the as-of"):
        make_instrument(maturity_date=date(2025, 6, 1))


# --- Credit facilities ---


def make_facility(**overrides: Any) -> CreditFacility:
    fields: dict[str, Any] = {
        **BASE,
        "facility_id": "RCF",
        "name": "Revolver",
        "committed": True,
        "security": "secured",
        "commitment": Decimal("300"),
        "drawn": Decimal("100"),
        "letters_of_credit": Decimal("150"),
        "maturity_date": date(2026, 11, 30),
    }
    fields.update(overrides)
    return CreditFacility(**fields)


def test_valid_facility() -> None:
    assert make_facility().commitment == Decimal("300")


def test_fully_used_facility_is_valid() -> None:
    # drawn 150 + LC 150 = commitment 300: allowed (boundary)
    assert make_facility(drawn=Decimal("150")).drawn == Decimal("150")


def test_usage_above_commitment_is_rejected() -> None:
    with pytest.raises(ValidationError, match="exceed commitment"):
        make_facility(drawn=Decimal("151"))


def test_expired_facility_is_rejected() -> None:
    with pytest.raises(ValidationError, match="expired"):
        make_facility(maturity_date=AS_OF)
