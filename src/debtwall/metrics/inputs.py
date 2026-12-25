"""Assemble one company's metric inputs from validated records.

This is the only place where metrics touch the Phase 1-2 data models. It
converts everything to USD millions and turns missing, undisclosed or
conflicting values into None, so the pure metric functions never see a
guessed number.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from debtwall.metrics.liquidity import FacilityInput
from debtwall.models.debt import BUCKET_ORDER, CreditFacility, DebtMaturityEntry, MaturityBucket
from debtwall.models.financial_fact import Metric
from debtwall.normalization.units import NormalizedFact, to_usd_millions
from debtwall.quality.checks import find_single_value


@dataclass(frozen=True)
class CompanyInputs:
    """All amounts in USD millions. None = missing, undisclosed or conflicting."""

    company_id: str
    as_of_date: date
    # Income statement and cash flow (the fiscal year ending as_of_date)
    operating_income: Decimal | None
    depreciation_and_amortization: Decimal | None
    interest_expense: Decimal | None
    operating_cash_flow: Decimal | None
    capital_expenditure: Decimal | None
    # Balance sheet at as_of_date
    cash_and_cash_equivalents: Decimal | None
    restricted_cash: Decimal | None
    total_current_assets: Decimal | None
    total_current_liabilities: Decimal | None
    short_term_borrowings: Decimal | None
    current_portion_long_term_debt: Decimal | None
    long_term_debt: Decimal | None
    current_lease_liabilities: Decimal | None
    noncurrent_lease_liabilities: Decimal | None
    # Phase 2 records. None = not collected for this company.
    maturity_schedule: dict[MaturityBucket, Decimal | None] | None
    facilities: tuple[FacilityInput, ...] | None


def _maturity_schedule(
    entries: Sequence[DebtMaturityEntry], company_id: str, as_of_date: date
) -> dict[MaturityBucket, Decimal | None] | None:
    own = [e for e in entries if e.company_id == company_id and e.as_of_date == as_of_date]
    if not own:
        return None
    schedule: dict[MaturityBucket, Decimal | None] = {}
    for bucket in BUCKET_ORDER:
        matches = [e for e in own if e.bucket == bucket]
        if len(matches) != 1 or matches[0].principal is None:
            schedule[bucket] = None  # absent, missing or conflicting
        else:
            entry = matches[0]
            schedule[bucket] = to_usd_millions(entry.principal, entry.scale, entry.currency)
    return schedule


def _facilities(
    facilities: Sequence[CreditFacility], company_id: str, as_of_date: date
) -> tuple[FacilityInput, ...]:
    def usd(value: Decimal, f: CreditFacility) -> Decimal:
        return to_usd_millions(value, f.scale, f.currency)

    return tuple(
        FacilityInput(
            facility_id=f.facility_id,
            committed=f.committed,
            commitment=usd(f.commitment, f),
            drawn=usd(f.drawn, f),
            letters_of_credit=usd(f.letters_of_credit, f),
            maturity_date=f.maturity_date,
        )
        for f in facilities
        if f.company_id == company_id and f.as_of_date == as_of_date
    )


def build_company_inputs(
    facts: Sequence[NormalizedFact],
    company_id: str,
    as_of_date: date,
    maturities: Sequence[DebtMaturityEntry] | None = None,
    facilities: Sequence[CreditFacility] | None = None,
) -> CompanyInputs:
    """Collect one company's inputs for the fiscal year / balance sheet ending as_of_date.

    Passing `facilities` asserts that the list is complete: a company with no
    entry in it is treated as having no credit facilities (zero headroom).
    Passing None means facility data was not collected (insufficient data).
    """

    def fact(metric: Metric) -> Decimal | None:
        value, _problem = find_single_value(facts, company_id, metric, as_of_date)
        return value

    return CompanyInputs(
        company_id=company_id,
        as_of_date=as_of_date,
        operating_income=fact(Metric.OPERATING_INCOME),
        depreciation_and_amortization=fact(Metric.DEPRECIATION_AND_AMORTIZATION),
        interest_expense=fact(Metric.INTEREST_EXPENSE),
        operating_cash_flow=fact(Metric.OPERATING_CASH_FLOW),
        capital_expenditure=fact(Metric.CAPITAL_EXPENDITURE),
        cash_and_cash_equivalents=fact(Metric.CASH_AND_CASH_EQUIVALENTS),
        restricted_cash=fact(Metric.RESTRICTED_CASH),
        total_current_assets=fact(Metric.TOTAL_CURRENT_ASSETS),
        total_current_liabilities=fact(Metric.TOTAL_CURRENT_LIABILITIES),
        short_term_borrowings=fact(Metric.SHORT_TERM_BORROWINGS),
        current_portion_long_term_debt=fact(Metric.CURRENT_PORTION_LONG_TERM_DEBT),
        long_term_debt=fact(Metric.LONG_TERM_DEBT),
        current_lease_liabilities=fact(Metric.CURRENT_LEASE_LIABILITIES),
        noncurrent_lease_liabilities=fact(Metric.NONCURRENT_LEASE_LIABILITIES),
        maturity_schedule=(
            None if maturities is None else _maturity_schedule(maturities, company_id, as_of_date)
        ),
        facilities=(
            None if facilities is None else _facilities(facilities, company_id, as_of_date)
        ),
    )
