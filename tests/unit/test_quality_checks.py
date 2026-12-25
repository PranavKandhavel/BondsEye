"""Tests for data-quality checks."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.ingestion.csv_loader import load_facts_from_csv
from debtwall.models.financial_fact import FinancialFact, Metric, Scale, ValueStatus
from debtwall.normalization.units import NormalizedFact, normalize_fact
from debtwall.quality.checks import (
    CheckStatus,
    check_balance_sheet_identity,
    find_duplicate_facts,
    find_unreported_facts,
)

SAMPLE_CSV = Path(__file__).parents[2] / "data" / "sample" / "fictional_airlines_fy2025.csv"
FY_END = date(2025, 12, 31)


def _bs(metric: Metric, value: str | None) -> NormalizedFact:
    fact = FinancialFact(
        company_id="TEST",
        company_name="Test Air",
        metric=metric,
        period_end=FY_END,
        value=Decimal(value) if value is not None else None,
        scale=Scale.MILLIONS,
        currency="USD",
        status=ValueStatus.REPORTED if value is not None else ValueStatus.MISSING,
        filing_date=date(2026, 2, 1),
        source="test",
    )
    return normalize_fact(fact)


def _balance(assets: str | None, liabilities: str, equity: str) -> list[NormalizedFact]:
    return [
        _bs(Metric.TOTAL_ASSETS, assets),
        _bs(Metric.TOTAL_LIABILITIES, liabilities),
        _bs(Metric.TOTAL_EQUITY, equity),
    ]


@pytest.mark.parametrize("company_id", ["ALPHA", "BETA"])
def test_sample_balance_sheets_balance(company_id: str) -> None:
    # Alpha: 17,000 = 14,000 + 3,000. Beta (after /1,000): 6,000 = 5,400 + 600.
    normalized = [normalize_fact(f) for f in load_facts_from_csv(SAMPLE_CSV)]
    result = check_balance_sheet_identity(normalized, company_id, FY_END)
    assert result.status == CheckStatus.PASS


def test_imbalance_is_flagged_not_fixed() -> None:
    # 17,000 vs 14,000 + 2,900 = 16,900: difference 100 > tolerance 1
    facts = _balance("17000", "14000", "2900")
    result = check_balance_sheet_identity(facts, "TEST", FY_END)
    assert result.status == CheckStatus.FAIL
    assert "difference 100" in result.message
    assert facts[0].value_usd_millions == Decimal("17000")  # data unchanged


def test_difference_equal_to_tolerance_passes() -> None:
    # difference exactly 1 with tolerance 1 -> pass (boundary is inclusive)
    result = check_balance_sheet_identity(_balance("17001", "14000", "3000"), "TEST", FY_END)
    assert result.status == CheckStatus.PASS


def test_difference_just_above_tolerance_fails() -> None:
    result = check_balance_sheet_identity(_balance("17001.01", "14000", "3000"), "TEST", FY_END)
    assert result.status == CheckStatus.FAIL


def test_custom_tolerance() -> None:
    facts = _balance("17003", "14000", "3000")
    assert check_balance_sheet_identity(facts, "TEST", FY_END).status == CheckStatus.FAIL
    loose = check_balance_sheet_identity(facts, "TEST", FY_END, tolerance=Decimal("5"))
    assert loose.status == CheckStatus.PASS


def test_missing_total_gives_not_assessed_not_pass() -> None:
    result = check_balance_sheet_identity(_balance(None, "14000", "3000"), "TEST", FY_END)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert "total_assets" in result.message


def test_duplicate_total_gives_not_assessed() -> None:
    facts = _balance("17000", "14000", "3000") + [_bs(Metric.TOTAL_ASSETS, "16000")]
    result = check_balance_sheet_identity(facts, "TEST", FY_END)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert "duplicate" in result.message


def test_find_duplicate_facts() -> None:
    facts = [nf.fact for nf in _balance("17000", "14000", "3000")]
    assert find_duplicate_facts(facts) == []
    conflicting = facts + [_bs(Metric.TOTAL_ASSETS, "16000").fact]
    assert find_duplicate_facts(conflicting) == [("TEST", Metric.TOTAL_ASSETS, None, FY_END)]


def test_sample_has_exactly_one_unreported_fact() -> None:
    unreported = find_unreported_facts(load_facts_from_csv(SAMPLE_CSV))
    assert [(f.company_id, f.metric) for f in unreported] == [("BETA", Metric.CAPITAL_EXPENDITURE)]
