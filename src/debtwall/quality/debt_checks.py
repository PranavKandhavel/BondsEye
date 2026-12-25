"""Reconciliation checks for debt, lease and maturity data.

Each check compares two disclosures that should agree (for example, the
maturity table and the balance sheet) and reports PASS, FAIL or
NOT_ASSESSED. Differences are shown, never forced to match.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from debtwall.models.debt import (
    BUCKET_ORDER,
    DebtInstrument,
    DebtMaturityEntry,
    LeaseLiabilitySummary,
    LeaseMaturityEntry,
    LeaseType,
    MaturityBucket,
)
from debtwall.models.financial_fact import Metric
from debtwall.normalization.units import NormalizedFact, to_usd_millions
from debtwall.quality.checks import CheckResult, CheckStatus, find_single_value

# Face (maturity table) and carrying (balance sheet) amounts legitimately
# differ by unamortized discounts and issuance costs, typically a few percent.
# 3% is a review trigger chosen for this project, not an accounting rule.
DEFAULT_FACE_VS_CARRYING_TOLERANCE = Decimal("0.03")
# For figures that should add up exactly, allow only rounding (USD millions).
DEFAULT_ROUNDING_TOLERANCE_USD_MILLIONS = Decimal("1")


def _maturity_schedule(
    entries: Sequence[DebtMaturityEntry], company_id: str, as_of_date: date
) -> tuple[dict[MaturityBucket, Decimal] | None, str | None]:
    """Return a complete schedule in USD millions, or the reason it is incomplete."""
    rows = [e for e in entries if e.company_id == company_id and e.as_of_date == as_of_date]
    schedule: dict[MaturityBucket, Decimal] = {}
    for bucket in BUCKET_ORDER:
        matches = [e for e in rows if e.bucket == bucket]
        if len(matches) > 1:
            return None, f"duplicate maturity entries for {bucket}"
        if not matches or matches[0].principal is None:
            return None, f"maturity for {bucket} is not available"
        entry = matches[0]
        schedule[bucket] = to_usd_millions(entry.principal, entry.scale, entry.currency)
    return schedule, None


def _relative_result(
    name: str, company_id: str, face: Decimal, carrying: Decimal, tolerance: Decimal, label: str
) -> CheckResult:
    difference = face - carrying
    if carrying == 0:
        status = CheckStatus.PASS if face == 0 else CheckStatus.FAIL
        share = "n/a"
    else:
        relative = abs(difference) / carrying
        status = CheckStatus.PASS if relative <= tolerance else CheckStatus.FAIL
        share = f"{relative:.2%}"
    message = (
        f"{label}: face {face} vs carrying {carrying} USD millions, difference {difference} "
        f"({share}; tolerance {tolerance:.0%}). A small positive difference is normally "
        "unamortized discount and issuance costs."
    )
    return CheckResult(name, company_id, status, message)


def check_maturities_vs_balance_sheet(
    entries: Sequence[DebtMaturityEntry],
    facts: Sequence[NormalizedFact],
    company_id: str,
    as_of_date: date,
    tolerance: Decimal = DEFAULT_FACE_VS_CARRYING_TOLERANCE,
) -> CheckResult:
    """Maturity-table total (face) vs current + non-current long-term debt (carrying)."""
    name = "maturities_vs_balance_sheet"
    schedule, problem = _maturity_schedule(entries, company_id, as_of_date)
    if schedule is None:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))

    carrying = Decimal(0)
    for metric in (Metric.CURRENT_PORTION_LONG_TERM_DEBT, Metric.LONG_TERM_DEBT):
        value, problem = find_single_value(facts, company_id, metric, as_of_date)
        if value is None:
            return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
        carrying += value

    face = sum(schedule.values(), Decimal(0))
    return _relative_result(name, company_id, face, carrying, tolerance, "total long-term debt")


def check_year_one_vs_current_portion(
    entries: Sequence[DebtMaturityEntry],
    facts: Sequence[NormalizedFact],
    company_id: str,
    as_of_date: date,
    tolerance: Decimal = DEFAULT_FACE_VS_CARRYING_TOLERANCE,
) -> CheckResult:
    """Year-1 maturities (face) vs current portion of long-term debt (carrying)."""
    name = "year_one_vs_current_portion"
    schedule, problem = _maturity_schedule(entries, company_id, as_of_date)
    if schedule is None:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
    carrying, problem = find_single_value(
        facts, company_id, Metric.CURRENT_PORTION_LONG_TERM_DEBT, as_of_date
    )
    if carrying is None:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
    face = schedule[MaturityBucket.YEAR_1]
    return _relative_result(name, company_id, face, carrying, tolerance, "debt due in year 1")


def check_instruments_roll_up(
    instruments: Sequence[DebtInstrument],
    entries: Sequence[DebtMaturityEntry],
    company_id: str,
    as_of_date: date,
    tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE_USD_MILLIONS,
) -> CheckResult:
    """Instrument repayments summed per bucket should equal the maturity table."""
    name = "instruments_roll_up"
    schedule, problem = _maturity_schedule(entries, company_id, as_of_date)
    if schedule is None:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
    own = [i for i in instruments if i.company_id == company_id and i.as_of_date == as_of_date]
    if not own:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, "no instruments recorded")

    mismatches = []
    for bucket in BUCKET_ORDER:
        rolled_up = sum(
            (to_usd_millions(i.repayments[bucket], i.scale, i.currency) for i in own), Decimal(0)
        )
        if abs(rolled_up - schedule[bucket]) > tolerance:
            mismatches.append(f"{bucket}: instruments {rolled_up} vs table {schedule[bucket]}")

    if mismatches:
        return CheckResult(name, company_id, CheckStatus.FAIL, "; ".join(mismatches))
    return CheckResult(
        name, company_id, CheckStatus.PASS, f"{len(own)} instruments match every bucket"
    )


def check_lease_present_values(
    lease_entries: Sequence[LeaseMaturityEntry],
    summaries: Sequence[LeaseLiabilitySummary],
    company_id: str,
    as_of_date: date,
    tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE_USD_MILLIONS,
) -> CheckResult:
    """Per lease type: total undiscounted payments - imputed interest = present value."""
    name = "lease_present_values"
    own_summaries = [
        s for s in summaries if s.company_id == company_id and s.as_of_date == as_of_date
    ]
    own_entries = [
        e for e in lease_entries if e.company_id == company_id and e.as_of_date == as_of_date
    ]
    if not own_summaries:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, "no lease summary recorded")

    details = []
    failed = False
    for lease_type in LeaseType:
        type_summaries = [s for s in own_summaries if s.lease_type == lease_type]
        type_entries = [e for e in own_entries if e.lease_type == lease_type]
        if not type_summaries and not type_entries:
            continue  # this company has no leases of this type
        if len(type_summaries) != 1:
            return CheckResult(
                name, company_id, CheckStatus.NOT_ASSESSED, f"need one {lease_type} lease summary"
            )
        buckets = [e.bucket for e in type_entries]
        if sorted(buckets) != sorted(BUCKET_ORDER) or any(
            e.undiscounted_payment is None for e in type_entries
        ):
            return CheckResult(
                name,
                company_id,
                CheckStatus.NOT_ASSESSED,
                f"{lease_type} lease schedule is incomplete or duplicated",
            )

        summary = type_summaries[0]
        undiscounted = sum(
            (to_usd_millions(e.undiscounted_payment, e.scale, e.currency) for e in type_entries),
            Decimal(0),
        )
        interest = to_usd_millions(summary.imputed_interest, summary.scale, summary.currency)
        present_value = to_usd_millions(summary.present_value, summary.scale, summary.currency)
        implied = undiscounted - interest
        if abs(implied - present_value) > tolerance:
            failed = True
        details.append(
            f"{lease_type}: {undiscounted} - {interest} = {implied} vs reported {present_value}"
        )

    status = CheckStatus.FAIL if failed else CheckStatus.PASS
    return CheckResult(name, company_id, status, "; ".join(details) + " (USD millions)")


def check_lease_liabilities_vs_balance_sheet(
    summaries: Sequence[LeaseLiabilitySummary],
    facts: Sequence[NormalizedFact],
    company_id: str,
    as_of_date: date,
    tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE_USD_MILLIONS,
) -> CheckResult:
    """Sum of lease present values vs current + non-current lease liabilities."""
    name = "lease_liabilities_vs_balance_sheet"
    own = [s for s in summaries if s.company_id == company_id and s.as_of_date == as_of_date]
    if not own:
        return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, "no lease summary recorded")

    balance_sheet = Decimal(0)
    for metric in (Metric.CURRENT_LEASE_LIABILITIES, Metric.NONCURRENT_LEASE_LIABILITIES):
        value, problem = find_single_value(facts, company_id, metric, as_of_date)
        if value is None:
            return CheckResult(name, company_id, CheckStatus.NOT_ASSESSED, str(problem))
        balance_sheet += value

    present_values = sum(
        (to_usd_millions(s.present_value, s.scale, s.currency) for s in own), Decimal(0)
    )
    difference = present_values - balance_sheet
    status = CheckStatus.PASS if abs(difference) <= tolerance else CheckStatus.FAIL
    message = (
        f"lease present values {present_values} vs balance sheet lease liabilities "
        f"{balance_sheet} USD millions (difference {difference})"
    )
    return CheckResult(name, company_id, status, message)
