"""Extraction of facts and maturities from a synthetic Company Facts payload."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from debtwall.ingestion.companyfacts import extract_company_facts, parse_usd_observations
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.models.company import Company
from debtwall.models.debt import MaturityBucket
from debtwall.models.financial_fact import Metric, Scale, ValueStatus
from debtwall.models.provenance import ExtractionMethod, ValidationStatus

REGISTRY = Path(__file__).parents[2] / "data" / "reference" / "airlines.csv"


def facts_for(result, metric: Metric):
    return [f for f in result.facts if f.metric == metric]


def test_registry_loads_and_keys_on_cik() -> None:
    companies = load_records_from_csv(REGISTRY, Company)
    assert {c.company_id for c in companies} == {"SPIRIT", "SOUTHWEST"}
    assert all(len(c.cik) == 10 for c in companies)
    # A CIK may be marked verified only with the date it was checked against the SEC.
    for c in companies:
        assert c.cik_verification in ("unverified", "verified")
        assert (c.verified_on is not None) == (c.cik_verification == "verified")


def test_only_periodic_usd_observations_are_parsed(companyfacts_payload) -> None:
    observations = parse_usd_observations(
        companyfacts_payload, "CashAndCashEquivalentsAtCarryingValue"
    )
    assert len(observations) == 4  # 8-K and EUR entries ignored
    assert {o.form for o in observations} == {"10-K", "10-Q"}


def test_every_filing_of_a_value_is_kept_with_provenance(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    cash_2022 = [
        f for f in facts_for(result, Metric.CASH_AND_CASH_EQUIVALENTS)
        if f.period_end == date(2022, 12, 31)
    ]
    # Reported in the FY2022 10-K and repeated in the FY2023 10-K
    assert sorted(f.filing_date for f in cash_2022) == [date(2023, 2, 15), date(2024, 2, 14)]
    fact = min(cash_2022, key=lambda f: f.filing_date)
    assert fact.value == D(1_300_000_000)
    assert fact.scale == Scale.UNITS
    assert fact.cik == "0000000001"
    assert fact.xbrl_tag == "CashAndCashEquivalentsAtCarryingValue"
    assert fact.accession_number == "0000000001-23-000010"
    assert fact.form_type == "10-K"
    assert fact.source_url.endswith("0000000001-23-000010-index.htm")
    assert fact.extraction_method == ExtractionMethod.SEC_COMPANY_FACTS
    assert fact.validation_status == ValidationStatus.UNVERIFIED
    assert "fy=2022" in fact.notes


def test_fy_label_is_not_used_to_identify_the_period(companyfacts_payload, company) -> None:
    # The FY2023 10-K's copy of the 2022 balance has fy=2023 but end=2022-12-31.
    result = extract_company_facts(companyfacts_payload, company)
    repeated = [
        f for f in facts_for(result, Metric.CASH_AND_CASH_EQUIVALENTS)
        if f.accession_number == "0000000001-24-000008" and "fy=2023" in f.notes
    ]
    assert {f.period_end for f in repeated} == {date(2022, 12, 31), date(2023, 12, 31)}


def test_tag_ranking_applies_per_period_and_filing(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    interest = facts_for(result, Metric.INTEREST_EXPENSE)
    fy22 = {f.filing_date.year: f for f in interest if f.period_end.year == 2022}
    # The FY2022 10-K's own value survives, under its own (rank 1) tag...
    assert fy22[min(fy22)].xbrl_tag == "InterestExpense"
    assert fy22[min(fy22)].value == D(150_000_000)
    # ...and the later filing's FY2022 comparative is kept as a separate
    # observation (point-in-time selection and conflict checks decide later).
    assert fy22[max(fy22)].xbrl_tag == "InterestExpenseNonoperating"
    assert fy22[max(fy22)].value == D(151_000_000)
    fy23 = [f for f in interest if f.period_end.year == 2023]
    assert [f.xbrl_tag for f in fy23] == ["InterestExpenseNonoperating"]
    assert len(interest) == 3


def test_later_retagging_does_not_erase_earlier_filing(company) -> None:
    # Regression (Spirit FY2022): the 2023 10-K used InterestExpenseDebt, the
    # 2025 10-K re-reported FY2022 under higher-ranked InterestExpenseNonoperating.
    # Ranking across filings dropped the 2023 value, so a 2023 cutoff saw nothing.
    def item(val, accn, filed):
        return {"val": val, "start": "2022-01-01", "end": "2022-12-31", "accn": accn,
                "form": "10-K", "filed": filed, "fy": 2022, "fp": "FY"}

    payload = {"cik": int(company.cik), "entityName": company.name, "facts": {"us-gaap": {
        "InterestExpenseDebt": {"units": {"USD": [item(139_905_000, "0001498710-23-000080", "2023-02-06"),
                                                   item(139_905_000, "0001498710-25-000008", "2025-03-03")]}},
        "InterestExpenseNonoperating": {"units": {"USD": [item(139_905_000, "0001498710-25-000008", "2025-03-03")]}},
    }}}
    interest = facts_for(extract_company_facts(payload, company), Metric.INTEREST_EXPENSE)
    by_accession = {f.accession_number: f.xbrl_tag for f in interest}
    assert by_accession == {"0001498710-23-000080": "InterestExpenseDebt",
                            "0001498710-25-000008": "InterestExpenseNonoperating"}


def test_quarterly_and_ytd_flows_keep_their_exact_dates(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    q3 = [f for f in facts_for(result, Metric.OPERATING_INCOME) if f.form_type == "10-Q"]
    assert {(f.period_start, f.value) for f in q3} == {
        (date(2023, 7, 1), D(120_000_000)),   # 3 months
        (date(2023, 1, 1), D(200_000_000)),   # 9 months year to date
    }


def test_flagged_tags_are_reported_not_used(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    assert any("CashCashEquivalentsRestrictedCash" in i and "restricted" in i for i in result.issues)
    assert any("LongTermDebtAndCapitalLeaseObligationsCurrent" in i for i in result.issues)
    current_debt_values = {f.value for f in facts_for(result, Metric.CURRENT_PORTION_LONG_TERM_DEBT)}
    assert D(850_000_000) not in current_debt_values


def test_lease_components_are_summed_and_gaps_noted(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    leases = {f.period_end.year: f for f in facts_for(result, Metric.CURRENT_LEASE_LIABILITIES)}
    # 2022: operating 250m + finance 50m = 300m
    assert leases[2022].value == D(300_000_000)
    assert leases[2022].xbrl_tag == "OperatingLeaseLiabilityCurrent+FinanceLeaseLiabilityCurrent"
    # 2023: finance lease not tagged -> operating only, with an issue to review
    assert leases[2023].value == D(260_000_000)
    assert any("FinanceLeaseLiabilityCurrent" in i and "2023-12-31" in i for i in result.issues)


def test_invalid_values_are_reported_not_crashing(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    assert facts_for(result, Metric.CAPITAL_EXPENDITURE) == []
    assert any("capital_expenditure" in i and "rejected" in i for i in result.issues)


def test_untagged_metric_is_reported(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    assert any(i.startswith("short_term_borrowings: no accepted XBRL tag") for i in result.issues)


def test_maturity_table_with_missing_bucket(companyfacts_payload, company) -> None:
    result = extract_company_facts(companyfacts_payload, company)
    table = {m.bucket: m for m in result.maturities}
    assert table[MaturityBucket.YEAR_1].principal == D(800_000_000)
    assert table[MaturityBucket.YEAR_5].principal == D(1_000_000_000)
    # Not tagged -> missing, never zero
    assert table[MaturityBucket.THEREAFTER].principal is None
    assert table[MaturityBucket.THEREAFTER].status == ValueStatus.MISSING
    assert table[MaturityBucket.YEAR_1].accession_number == "0000000001-23-000010"


def test_payload_for_another_company_is_refused(companyfacts_payload, company) -> None:
    companyfacts_payload["cik"] = 2
    with pytest.raises(ValueError, match="payload is for CIK 2"):
        extract_company_facts(companyfacts_payload, company)
