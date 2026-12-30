"""Manual verification workflow and the end-to-end SEC -> metrics path."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from debtwall.ingestion.companyfacts import extract_company_facts
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.ingestion.point_in_time import (
    annual_periods_only,
    select_facts_as_of,
    select_maturities_as_of,
)
from debtwall.metrics.inputs import build_company_inputs
from debtwall.metrics.report import compute_company_metrics
from debtwall.metrics.result import MetricStatus
from debtwall.models.financial_fact import FinancialFact, Metric, Scale, ValueStatus
from debtwall.models.provenance import ValidationStatus
from debtwall.models.verification import VerificationEntry
from debtwall.normalization.units import normalize_fact
from debtwall.quality.verification import (
    apply_fact_verifications,
    apply_maturity_verifications,
    pending_verification,
)

ROOT = Path(__file__).parents[2]
A22 = "0000000001-23-000010"
FY22_END = date(2022, 12, 31)


def entry(**overrides: Any) -> VerificationEntry:
    fields: dict[str, Any] = dict(
        company_id="FIXTURE", record_type="financial_fact", item="cash_and_cash_equivalents",
        period_end=FY22_END, accession_number=A22, scale="units",
        extracted_value=D(1_300_000_000), outcome="verified",
        document_location="10-K p.60, balance sheet", verified_by="student",
        verified_on=date(2026, 12, 25),
    )
    fields.update(overrides)
    return VerificationEntry(**fields)


def fixture_facts(payload, company, cutoff=date(2023, 12, 31)):
    facts = extract_company_facts(payload, company).facts
    return select_facts_as_of(facts, cutoff).selected


# --- Log entry rules ---


def test_correction_needs_new_value_and_reason() -> None:
    with pytest.raises(ValidationError, match="different"):
        entry(outcome="corrected", verified_value=D(1_300_000_000), reason="x")
    with pytest.raises(ValidationError, match="reason"):
        entry(outcome="corrected", verified_value=D(1_250_000_000))


def test_verified_with_different_value_must_be_a_correction() -> None:
    with pytest.raises(ValidationError, match="use 'corrected'"):
        entry(verified_value=D(1))


def test_rejection_needs_reason_and_no_value() -> None:
    with pytest.raises(ValidationError, match="reason"):
        entry(outcome="rejected")
    with pytest.raises(ValidationError, match="must not have"):
        entry(outcome="rejected", reason="wrong concept", verified_value=D(1))


def test_item_must_match_record_type() -> None:
    with pytest.raises(ValidationError, match="not valid"):
        entry(record_type="debt_maturity", item="cash_and_cash_equivalents")


def _check_manual_provenance(record) -> None:
    # Hand-entered rows must say where they came from, and must not claim
    # verification unless a verification log entry did it.
    assert record.accession_number and record.source_url and record.filing_date
    assert record.extraction_method == "manual_entry"
    assert record.validation_status == ValidationStatus.UNVERIFIED


def test_verification_log_and_manual_facts_load_with_provenance() -> None:
    load_records_from_csv(ROOT / "data/verification/verification_log.csv", VerificationEntry)
    for fact in load_records_from_csv(ROOT / "data/manual/manual_facts.csv", FinancialFact):
        _check_manual_provenance(fact)
        assert fact.notes, "a manual fact must explain where in the filing it was read"


# --- Applying decisions ---


def test_verified_updates_status_and_keeps_value(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    updated, report = apply_fact_verifications(facts, [entry()])
    cash = next(f for f in updated if f.metric == Metric.CASH_AND_CASH_EQUIVALENTS
                and f.period_end == FY22_END)
    assert cash.validation_status == ValidationStatus.VERIFIED
    assert cash.value == D(1_300_000_000)
    assert "10-K p.60" in cash.notes
    assert report.applied == 1


def test_correction_replaces_value_with_reason(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    fix = entry(outcome="corrected", verified_value=D(1_250_000_000), reason="XBRL tag mismatch")
    updated, _ = apply_fact_verifications(facts, [fix])
    cash = next(f for f in updated if f.metric == Metric.CASH_AND_CASH_EQUIVALENTS
                and f.period_end == FY22_END)
    assert cash.value == D(1_250_000_000)
    assert cash.validation_status == ValidationStatus.CORRECTED
    assert "XBRL tag mismatch" in cash.notes


def test_rejected_value_is_excluded(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    updated, report = apply_fact_verifications(
        facts, [entry(outcome="rejected", reason="includes restricted cash")]
    )
    assert len(updated) == len(facts) - 1
    assert "includes restricted cash" in report.rejected[0]


def test_stale_log_entry_is_not_applied(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    stale = entry(extracted_value=D(1_299_000_000))  # not what was extracted
    updated, report = apply_fact_verifications(facts, [stale])
    assert report.applied == 0
    assert "decision not applied" in report.mismatches[0]
    assert updated == facts


def test_unmatched_entries_are_reported(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    _, report = apply_fact_verifications(facts, [entry(accession_number="0000000001-99-000001")])
    assert len(report.unmatched) == 1


def test_maturity_verification(companyfacts_payload, company) -> None:
    maturities = select_maturities_as_of(
        extract_company_facts(companyfacts_payload, company).maturities, date(2023, 12, 31)
    ).selected
    check = entry(record_type="debt_maturity", item="year_1", extracted_value=D(800_000_000),
                  document_location="10-K p.84, Note 7")
    updated, report = apply_maturity_verifications(maturities, [check])
    year_1 = next(m for m in updated if m.bucket == "year_1")
    assert year_1.validation_status == ValidationStatus.VERIFIED
    assert report.applied == 1


def test_pending_list_has_links_and_shrinks_after_verification(companyfacts_payload, company) -> None:
    facts = fixture_facts(companyfacts_payload, company)
    before = pending_verification(facts, [])
    assert any("cash_and_cash_equivalents | 2022-12-31" in line and "-index.htm" in line
               for line in before)
    updated, _ = apply_fact_verifications(facts, [entry()])
    assert len(pending_verification(updated, [])) == len(before) - 1


# --- End to end: SEC payload -> point in time -> metrics ---


def test_sec_facts_flow_into_metrics(companyfacts_payload, company) -> None:
    extraction = extract_company_facts(companyfacts_payload, company)
    cutoff = date(2023, 12, 31)
    facts = annual_periods_only(select_facts_as_of(extraction.facts, cutoff).selected)
    maturities = select_maturities_as_of(extraction.maturities, cutoff).selected
    normalized = [normalize_fact(f) for f in facts]

    inputs = build_company_inputs(normalized, "FIXTURE", FY22_END, maturities, facilities=[])
    metrics = compute_company_metrics(inputs)

    # 1,300,000,000 dollars -> 1,300 USD millions
    assert metrics["eligible_cash"].value == D(1300)
    # 400 / 150 (InterestExpense ranked first for 2022) = 2.67
    assert metrics["interest_coverage"].value.quantize(D("0.01")) == D("2.67")
    # Short-term borrowings is not tagged: maturities cannot be summed. The
    # absence of a tag is not evidence of zero.
    assert metrics["maturities_within_horizon"].status == MetricStatus.INSUFFICIENT_DATA
    assert "short_term_borrowings" in metrics["maturities_within_horizon"].explanation


def test_manual_entry_fills_a_documented_gap(companyfacts_payload, company) -> None:
    extraction = extract_company_facts(companyfacts_payload, company)
    cutoff = date(2023, 12, 31)
    # An analyst read the balance sheet: no short-term borrowings line exists,
    # so they record a reported zero, with the reason and filing link.
    manual = FinancialFact(
        company_id="FIXTURE", company_name="Fixture Air", metric=Metric.SHORT_TERM_BORROWINGS,
        period_end=FY22_END, value=D(0), scale=Scale.UNITS, currency="USD",
        status=ValueStatus.REPORTED, filing_date=date(2023, 2, 15),
        source="Manual entry from 10-K balance sheet",
        notes="No short-term borrowings line on the balance sheet; recorded as zero",
        cik="0000000001", accession_number=A22,
    )
    facts = annual_periods_only(select_facts_as_of([*extraction.facts, manual], cutoff).selected)
    maturities = select_maturities_as_of(extraction.maturities, cutoff).selected
    inputs = build_company_inputs([normalize_fact(f) for f in facts], "FIXTURE", FY22_END,
                                  maturities, facilities=[])
    metrics = compute_company_metrics(inputs)
    # 800 (year 1) + 0 = 800; cash coverage 1,300 / 800 = 1.625
    assert metrics["maturities_within_horizon"].value == D(800)
    assert metrics["cash_coverage"].value == D("1.625")


def test_manual_debt_files_load_with_provenance() -> None:
    from debtwall.models.debt import CreditFacility, DebtMaturityEntry
    for path, model in (("data/manual/credit_facilities.csv", CreditFacility),
                        ("data/manual/debt_maturities.csv", DebtMaturityEntry)):
        for record in load_records_from_csv(ROOT / path, model):
            _check_manual_provenance(record)
