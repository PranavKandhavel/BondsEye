"""Tests for debt and lease reconciliation checks (hand-calculated expectations)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.models.debt import (
    CreditFacility,
    DebtInstrument,
    DebtMaturityEntry,
    LeaseLiabilitySummary,
    LeaseMaturityEntry,
)
from debtwall.normalization.units import normalize_fact
from debtwall.quality.checks import CheckStatus
from debtwall.quality.debt_checks import (
    check_instruments_roll_up,
    check_lease_liabilities_vs_balance_sheet,
    check_lease_present_values,
    check_maturities_vs_balance_sheet,
    check_year_one_vs_current_portion,
)

SAMPLE = Path(__file__).parents[2] / "data" / "sample"
AS_OF = date(2025, 12, 31)


@pytest.fixture(scope="module")
def facts():
    return [normalize_fact(f) for f in load_facts_from_csv(SAMPLE / "fictional_airlines_fy2025.csv")]


@pytest.fixture(scope="module")
def maturities() -> list[DebtMaturityEntry]:
    return load_records_from_csv(SAMPLE / "debt_maturities_fy2025.csv", DebtMaturityEntry)


@pytest.fixture(scope="module")
def instruments() -> list[DebtInstrument]:
    return load_records_from_csv(SAMPLE / "debt_instruments_fy2025.csv", DebtInstrument)


@pytest.fixture(scope="module")
def lease_entries() -> list[LeaseMaturityEntry]:
    return load_records_from_csv(SAMPLE / "lease_maturities_fy2025.csv", LeaseMaturityEntry)


@pytest.fixture(scope="module")
def lease_summaries() -> list[LeaseLiabilitySummary]:
    return load_records_from_csv(
        SAMPLE / "lease_liability_summaries_fy2025.csv", LeaseLiabilitySummary
    )


def test_sample_files_load(maturities, instruments, lease_entries, lease_summaries) -> None:
    facilities = load_records_from_csv(SAMPLE / "credit_facilities_fy2025.csv", CreditFacility)
    assert (len(maturities), len(instruments), len(lease_entries), len(lease_summaries)) == (
        12, 10, 24, 4,
    )
    assert len(facilities) == 2


# --- Maturity table vs balance sheet ---


def test_alpha_face_vs_carrying(maturities, facts) -> None:
    # Face 800+1,100+900+1,200+1,000+2,600 = 7,600; carrying 800+6,700 = 7,500.
    # Difference 100 / 7,500 = 1.33% <= 3% -> PASS, with the difference shown.
    result = check_maturities_vs_balance_sheet(maturities, facts, "ALPHA", AS_OF)
    assert result.status == CheckStatus.PASS
    assert "difference 100" in result.message
    assert "1.33%" in result.message


def test_beta_face_vs_carrying_after_unit_conversion(maturities, facts) -> None:
    # Beta reports in thousands: face 3,050,000 -> 3,050m; carrying 3,000m; 1.67%.
    result = check_maturities_vs_balance_sheet(maturities, facts, "BETA", AS_OF)
    assert result.status == CheckStatus.PASS
    assert "1.67%" in result.message


def _schedule(values: list[str | None]) -> list[DebtMaturityEntry]:
    buckets = ["year_1", "year_2", "year_3", "year_4", "year_5", "thereafter"]
    return [
        DebtMaturityEntry(
            company_id="ALPHA", as_of_date=AS_OF, scale="millions", currency="USD",
            filing_date=date(2026, 2, 12), source="test", bucket=bucket,
            principal=Decimal(v) if v is not None else None,
            status="reported" if v is not None else "missing",
        )
        for bucket, v in zip(buckets, values)
    ]


def test_face_vs_carrying_boundary(facts) -> None:
    # Carrying 7,500. 3% of 7,500 = 225. Face 7,725 -> exactly 3% -> PASS.
    at_limit = _schedule(["800", "1100", "900", "1200", "1000", "2725"])
    assert check_maturities_vs_balance_sheet(at_limit, facts, "ALPHA", AS_OF).status == CheckStatus.PASS
    # Face 7,726 -> just above 3% -> FAIL.
    above = _schedule(["800", "1100", "900", "1200", "1000", "2726"])
    assert check_maturities_vs_balance_sheet(above, facts, "ALPHA", AS_OF).status == CheckStatus.FAIL


def test_missing_bucket_gives_not_assessed(facts) -> None:
    incomplete = _schedule(["800", None, "900", "1200", "1000", "2600"])
    result = check_maturities_vs_balance_sheet(incomplete, facts, "ALPHA", AS_OF)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert "year_2" in result.message


def test_duplicate_bucket_gives_not_assessed(facts) -> None:
    duplicated = _schedule(["800", "1100", "900", "1200", "1000", "2600"]) + _schedule(
        ["700", "0", "0", "0", "0", "0"]
    )[:1]
    result = check_maturities_vs_balance_sheet(duplicated, facts, "ALPHA", AS_OF)
    assert result.status == CheckStatus.NOT_ASSESSED
    assert "duplicate" in result.message


@pytest.mark.parametrize("company_id", ["ALPHA", "BETA"])
def test_year_one_matches_current_portion(maturities, facts, company_id: str) -> None:
    # Alpha 800 vs 800; Beta 1,200m vs 1,200m.
    result = check_year_one_vs_current_portion(maturities, facts, company_id, AS_OF)
    assert result.status == CheckStatus.PASS


# --- Instruments roll up ---


@pytest.mark.parametrize("company_id", ["ALPHA", "BETA"])
def test_sample_instruments_roll_up(instruments, maturities, company_id: str) -> None:
    result = check_instruments_roll_up(instruments, maturities, company_id, AS_OF)
    assert result.status == CheckStatus.PASS


def test_roll_up_mismatch_is_reported_per_bucket(instruments) -> None:
    # Table says year 1 = 900, instruments give 800 (300 + 500).
    table = _schedule(["900", "1100", "900", "1200", "1000", "2600"])
    result = check_instruments_roll_up(instruments, table, "ALPHA", AS_OF)
    assert result.status == CheckStatus.FAIL
    assert "year_1: instruments 800 vs table 900" in result.message


def test_no_instruments_gives_not_assessed(maturities) -> None:
    result = check_instruments_roll_up([], maturities, "ALPHA", AS_OF)
    assert result.status == CheckStatus.NOT_ASSESSED


# --- Leases ---


@pytest.mark.parametrize("company_id", ["ALPHA", "BETA"])
def test_sample_lease_present_values(lease_entries, lease_summaries, company_id: str) -> None:
    # Alpha operating: 2,100 - 400 = 1,700; finance: 500 - 100 = 400.
    result = check_lease_present_values(lease_entries, lease_summaries, company_id, AS_OF)
    assert result.status == CheckStatus.PASS


def test_alpha_lease_message_shows_arithmetic(lease_entries, lease_summaries) -> None:
    result = check_lease_present_values(lease_entries, lease_summaries, "ALPHA", AS_OF)
    assert "operating: 2100 - 400 = 1700" in result.message
    assert "finance: 500 - 100 = 400" in result.message


def test_lease_pv_mismatch_fails(lease_entries, lease_summaries) -> None:
    wrong = [
        s.model_copy(update={"present_value": Decimal("1800")})
        if (s.company_id, s.lease_type) == ("ALPHA", "operating") else s
        for s in lease_summaries
    ]
    result = check_lease_present_values(lease_entries, wrong, "ALPHA", AS_OF)
    assert result.status == CheckStatus.FAIL


def test_incomplete_lease_schedule_gives_not_assessed(lease_entries, lease_summaries) -> None:
    partial = [e for e in lease_entries if not (e.company_id == "ALPHA" and e.bucket == "year_3")]
    result = check_lease_present_values(partial, lease_summaries, "ALPHA", AS_OF)
    assert result.status == CheckStatus.NOT_ASSESSED


@pytest.mark.parametrize("company_id", ["ALPHA", "BETA"])
def test_lease_liabilities_match_balance_sheet(lease_summaries, facts, company_id: str) -> None:
    # Alpha 1,700 + 400 = 2,100 = 300 + 1,800. Beta 820 + 200 = 1,020 = 120 + 900.
    result = check_lease_liabilities_vs_balance_sheet(lease_summaries, facts, company_id, AS_OF)
    assert result.status == CheckStatus.PASS


def test_no_lease_summary_gives_not_assessed(facts) -> None:
    result = check_lease_liabilities_vs_balance_sheet([], facts, "ALPHA", AS_OF)
    assert result.status == CheckStatus.NOT_ASSESSED
