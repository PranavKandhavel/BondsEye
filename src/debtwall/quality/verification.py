"""Apply human verification decisions to extracted records.

Automated extraction proposes; a person verifies. This module never changes
a value on its own: it applies decisions recorded in the verification log,
keeping the reason and document location in the record's notes.

Matching is strict (company, item, period end, accession number, and the
extracted value itself). If the log refers to a value that is no longer what
was extracted, the decision is NOT applied and a mismatch is reported.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TypeVar

from debtwall.models.debt import DebtMaturityEntry
from debtwall.models.financial_fact import FinancialFact, Metric
from debtwall.models.provenance import ValidationStatus
from debtwall.models.verification import RecordType, VerificationEntry, VerificationOutcome

RecordT = TypeVar("RecordT", FinancialFact, DebtMaturityEntry)

# Figures that drive the screening metrics and therefore need human checking.
MATERIAL_METRICS: frozenset[Metric] = frozenset({
    Metric.CASH_AND_CASH_EQUIVALENTS,
    Metric.SHORT_TERM_BORROWINGS,
    Metric.CURRENT_PORTION_LONG_TERM_DEBT,
    Metric.LONG_TERM_DEBT,
    Metric.CURRENT_LEASE_LIABILITIES,
    Metric.NONCURRENT_LEASE_LIABILITIES,
    Metric.OPERATING_INCOME,
    Metric.DEPRECIATION_AND_AMORTIZATION,
    Metric.INTEREST_EXPENSE,
    Metric.OPERATING_CASH_FLOW,
    Metric.CAPITAL_EXPENDITURE,
})


@dataclass
class VerificationReport:
    applied: int = 0
    rejected: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)
    unmatched: list[VerificationEntry] = field(default_factory=list)


def _apply(
    records: Sequence[RecordT],
    entries: Sequence[VerificationEntry],
    record_type: RecordType,
    item_of: Callable[[RecordT], str],
    period_end_of: Callable[[RecordT], object],
    value_field: str,
) -> tuple[list[RecordT], VerificationReport]:
    report = VerificationReport()
    relevant = [e for e in entries if e.record_type == record_type]
    used: set[int] = set()
    output: list[RecordT] = []

    for record in records:
        decision = None
        for index, entry in enumerate(relevant):
            if (
                entry.company_id == record.company_id
                and entry.item == item_of(record)
                and entry.period_end == period_end_of(record)
                and entry.accession_number == record.accession_number
            ):
                decision, used_index = entry, index
                break
        if decision is None:
            output.append(record)
            continue
        used.add(used_index)

        current: Decimal | None = getattr(record, value_field)
        if current != decision.extracted_value or record.scale != decision.scale:
            report.mismatches.append(
                f"{record.company_id} {decision.item} {decision.period_end}: log says extracted "
                f"{decision.extracted_value} {decision.scale}, record has {current} {record.scale}; "
                "decision not applied"
            )
            output.append(record)
            continue

        note = f"{decision.outcome} by {decision.verified_by} on {decision.verified_on} " \
               f"({decision.document_location})"
        if decision.reason:
            note += f": {decision.reason}"
        notes = f"{record.notes}; {note}" if record.notes else note

        if decision.outcome == VerificationOutcome.REJECTED:
            report.rejected.append(f"{record.company_id} {decision.item} {decision.period_end}: {decision.reason}")
            continue  # excluded from analysis; the log keeps the audit trail

        update = {"validation_status": ValidationStatus(decision.outcome.value), "notes": notes}
        if decision.outcome == VerificationOutcome.CORRECTED:
            update[value_field] = decision.verified_value
        # Re-validate rather than model_copy, so a correction cannot create an invalid record.
        output.append(type(record).model_validate({**record.model_dump(), **update}))
        report.applied += 1

    report.unmatched = [e for i, e in enumerate(relevant) if i not in used]
    return output, report


def apply_fact_verifications(
    facts: Sequence[FinancialFact], entries: Sequence[VerificationEntry]
) -> tuple[list[FinancialFact], VerificationReport]:
    return _apply(
        facts, entries, RecordType.FINANCIAL_FACT,
        item_of=lambda f: f.metric.value, period_end_of=lambda f: f.period_end, value_field="value",
    )


def apply_maturity_verifications(
    entries_to_check: Sequence[DebtMaturityEntry], entries: Sequence[VerificationEntry]
) -> tuple[list[DebtMaturityEntry], VerificationReport]:
    return _apply(
        entries_to_check, entries, RecordType.DEBT_MATURITY,
        item_of=lambda m: m.bucket.value, period_end_of=lambda m: m.as_of_date,
        value_field="principal",
    )


def pending_verification(
    facts: Sequence[FinancialFact], maturities: Sequence[DebtMaturityEntry]
) -> list[str]:
    """Material, still-unverified items, each with a link to its filing."""
    lines = []
    for fact in facts:
        if fact.metric in MATERIAL_METRICS and fact.validation_status == ValidationStatus.UNVERIFIED:
            lines.append(
                f"{fact.company_id} | financial_fact | {fact.metric} | {fact.period_end} | "
                f"{fact.value} {fact.scale} | {fact.accession_number} | {fact.source_url}"
            )
    for entry in maturities:
        if entry.validation_status == ValidationStatus.UNVERIFIED:
            lines.append(
                f"{entry.company_id} | debt_maturity | {entry.bucket} | {entry.as_of_date} | "
                f"{entry.principal} {entry.scale} | {entry.accession_number} | {entry.source_url}"
            )
    return lines
