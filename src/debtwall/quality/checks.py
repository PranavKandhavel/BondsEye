"""Data-quality checks.

Checks only *flag* problems. They never adjust a value to make it pass:
a correction must be a deliberate, documented human decision.
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from debtwall.models.financial_fact import FinancialFact, Metric
from debtwall.normalization.units import NormalizedFact

# Statements round each line (e.g. to the nearest million), so totals may not
# add up exactly. 1 USD million is a small allowance for that rounding, not a
# banking standard. Callers can pass a different tolerance.
DEFAULT_BALANCE_TOLERANCE_USD_MILLIONS = Decimal("1")


class CheckStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    # Required inputs are missing or ambiguous, so no conclusion is possible.
    NOT_ASSESSED = "not_assessed"


@dataclass(frozen=True)
class CheckResult:
    check_name: str
    company_id: str
    status: CheckStatus
    message: str


FactKey = tuple[str, Metric, date | None, date]


def fact_key(fact: FinancialFact) -> FactKey:
    return (fact.company_id, fact.metric, fact.period_start, fact.period_end)


def find_duplicate_facts(facts: Sequence[FinancialFact]) -> list[FactKey]:
    """Return keys that appear more than once (same company, metric and period)."""
    counts = Counter(fact_key(fact) for fact in facts)
    return [key for key, count in counts.items() if count > 1]


def find_unreported_facts(facts: Sequence[FinancialFact]) -> list[FinancialFact]:
    """Return facts that have no value (missing or not disclosed), for review."""
    return [fact for fact in facts if fact.value is None]


def find_single_value(
    facts: Sequence[NormalizedFact], company_id: str, metric: Metric, period_end: date
) -> tuple[Decimal | None, str | None]:
    """Return (value in USD millions, None), or (None, reason it is unusable).

    A value is unusable if it is absent, has no number, or appears more than
    once (conflicting duplicates must be resolved by a person, not by us).
    """
    matches = [
        nf
        for nf in facts
        if nf.fact.company_id == company_id
        and nf.fact.metric == metric
        and nf.fact.period_end == period_end
    ]
    if len(matches) > 1:
        return None, f"duplicate values for {metric}"
    if not matches or matches[0].value_usd_millions is None:
        return None, f"{metric} is not available"
    return matches[0].value_usd_millions, None


def check_balance_sheet_identity(
    facts: Sequence[NormalizedFact],
    company_id: str,
    period_end: date,
    tolerance: Decimal = DEFAULT_BALANCE_TOLERANCE_USD_MILLIONS,
) -> CheckResult:
    """Check that total assets = total liabilities + total equity."""
    name = "balance_sheet_identity"
    required = (Metric.TOTAL_ASSETS, Metric.TOTAL_LIABILITIES, Metric.TOTAL_EQUITY)
    values: dict[Metric, Decimal] = {}

    for metric in required:
        value, problem = find_single_value(facts, company_id, metric, period_end)
        if value is None:
            return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
        values[metric] = value

    assets = values[Metric.TOTAL_ASSETS]
    liabilities_plus_equity = values[Metric.TOTAL_LIABILITIES] + values[Metric.TOTAL_EQUITY]
    difference = assets - liabilities_plus_equity
    detail = (
        f"assets {assets} vs liabilities + equity {liabilities_plus_equity} "
        f"(difference {difference}, tolerance {tolerance}) USD millions"
    )
    status = CheckStatus.PASS if abs(difference) <= tolerance else CheckStatus.FAIL
    return CheckResult(name, company_id, status, detail)
