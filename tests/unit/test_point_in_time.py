"""Point-in-time selection: only what was public at the cutoff is used."""

from datetime import date
from decimal import Decimal as D

from debtwall.ingestion.companyfacts import extract_company_facts
from debtwall.ingestion.point_in_time import (
    annual_periods_only,
    select_facts_as_of,
    select_maturities_as_of,
)
from debtwall.models.financial_fact import Metric


def pick(selection, metric: Metric, end: date, start: date | None = None):
    matches = [
        f for f in selection.selected
        if f.metric == metric and f.period_end == end and f.period_start == start
    ]
    assert len(matches) <= 1
    return matches[0] if matches else None


def test_filings_after_cutoff_are_invisible(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    selection = select_facts_as_of(facts, date(2023, 12, 31))
    # FY2023 10-K was filed 2024-02-14: its 2023-12-31 cash is not known yet
    assert pick(selection, Metric.CASH_AND_CASH_EQUIVALENTS, date(2023, 12, 31)) is None
    # The latest balance sheet known at the cutoff is the Q3 10-Q
    q3 = pick(selection, Metric.CASH_AND_CASH_EQUIVALENTS, date(2023, 9, 30))
    assert q3 is not None and q3.value == D(900_000_000)
    assert selection.excluded_after_cutoff > 0


def test_comparative_copy_filed_later_is_not_used_before_it_exists(
    companyfacts_payload, company
) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    cash = pick(select_facts_as_of(facts, date(2023, 12, 31)),
                Metric.CASH_AND_CASH_EQUIVALENTS, date(2022, 12, 31))
    assert cash.accession_number == "0000000001-23-000010"  # the original 10-K


def test_amendment_supersedes_original_only_after_it_is_filed(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    end = date(2022, 12, 31)
    before = pick(select_facts_as_of(facts, date(2023, 3, 31)),
                  Metric.CURRENT_PORTION_LONG_TERM_DEBT, end)
    after_selection = select_facts_as_of(facts, date(2023, 6, 30))
    after = pick(after_selection, Metric.CURRENT_PORTION_LONG_TERM_DEBT, end)
    assert before.value == D(800_000_000)    # 10-K/A not filed until 2023-04-01
    assert after.value == D(820_000_000)     # amendment now public
    assert after.form_type == "10-K/A"
    revision = next(r for r in after_selection.revisions
                    if r.key[1] == Metric.CURRENT_PORTION_LONG_TERM_DEBT)
    assert (revision.earlier_value, revision.selected_value) == (D(800_000_000), D(820_000_000))


def test_restatement_is_used_only_once_public_and_recorded(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    fy22 = (date(2022, 1, 1), date(2022, 12, 31))
    at_2023 = pick(select_facts_as_of(facts, date(2023, 12, 31)),
                   Metric.OPERATING_INCOME, fy22[1], fy22[0])
    later = select_facts_as_of(facts, date(2024, 6, 30))
    at_2024 = pick(later, Metric.OPERATING_INCOME, fy22[1], fy22[0])
    assert at_2023.value == D(400_000_000)   # as originally reported
    assert at_2024.value == D(380_000_000)   # restated figure, public from 2024-02-14
    assert any(r.earlier_value == D(400_000_000) for r in later.revisions)


def test_same_day_disagreement_is_an_unresolved_conflict(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    original = next(f for f in facts if f.metric == Metric.LONG_TERM_DEBT)
    clash = original.model_copy(update={
        "value": D(6_800_000_000), "accession_number": "0000000001-23-000011"
    })
    selection = select_facts_as_of([original, clash], date(2023, 12, 31))
    assert selection.selected == []  # nothing chosen: a person must decide
    assert len(selection.conflicts) == 1
    assert {v for _, v in selection.conflicts[0].values} == {D(6_700_000_000), D(6_800_000_000)}


def test_reselection_is_reproducible(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    first = select_facts_as_of(facts, date(2023, 12, 31)).selected
    second = select_facts_as_of(list(reversed(facts)), date(2023, 12, 31)).selected
    key = lambda f: (f.metric, f.period_start or date.min, f.period_end)  # noqa: E731
    assert sorted(first, key=key) == sorted(second, key=key)


def test_annual_filter_drops_quarter_and_ytd(companyfacts_payload, company) -> None:
    facts = extract_company_facts(companyfacts_payload, company).facts
    selected = select_facts_as_of(facts, date(2023, 12, 31)).selected
    annual = annual_periods_only(selected)
    op_income = [f for f in annual if f.metric == Metric.OPERATING_INCOME]
    assert [(f.period_start, f.period_end) for f in op_income] == [
        (date(2022, 1, 1), date(2022, 12, 31))
    ]
    # Balance-sheet facts are always kept
    assert any(f.metric == Metric.CASH_AND_CASH_EQUIVALENTS for f in annual)


def test_maturity_selection(companyfacts_payload, company) -> None:
    entries = extract_company_facts(companyfacts_payload, company).maturities
    assert select_maturities_as_of(entries, date(2023, 1, 31)).selected == []  # before the 10-K
    selected = select_maturities_as_of(entries, date(2023, 12, 31)).selected
    assert len(selected) == 6
