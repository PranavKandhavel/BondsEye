"""Point-in-time selection: what was publicly known on a given date?

Rule: for a cutoff date, consider only records with filing_date <= cutoff.
For each fact (company, metric, period), use the one from the latest such
filing. That reflects the best information available at the cutoff,
including amendments and restated comparatives filed before it, and nothing
filed after it.

- If earlier filings reported a different value, a Revision is recorded for
  review (it is information, not an error).
- If two filings made on the *same* latest date disagree, nothing is chosen:
  an UnresolvedConflict is recorded and a person must decide.
"""

from collections import defaultdict
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Generic, TypeVar

from debtwall.models.debt import DebtMaturityEntry
from debtwall.models.financial_fact import FinancialFact, PeriodType

RecordT = TypeVar("RecordT", FinancialFact, DebtMaturityEntry)

# A fiscal year is 52-53 weeks (364-371 days) or a calendar year (365-366);
# 350-380 days accepts those and rejects quarters and 9-month year-to-date.
ANNUAL_MIN_DAYS = 350
ANNUAL_MAX_DAYS = 380


@dataclass(frozen=True)
class Revision:
    key: Hashable
    earlier_value: Decimal | None
    earlier_accession: str | None
    selected_value: Decimal | None
    selected_accession: str | None


@dataclass(frozen=True)
class UnresolvedConflict:
    key: Hashable
    filing_date: date
    values: tuple[tuple[str | None, Decimal | None], ...]  # (accession, value)


@dataclass
class Selection(Generic[RecordT]):
    cutoff: date
    selected: list[RecordT] = field(default_factory=list)
    revisions: list[Revision] = field(default_factory=list)
    conflicts: list[UnresolvedConflict] = field(default_factory=list)
    excluded_after_cutoff: int = 0


def _select(
    records: Sequence[RecordT],
    cutoff: date,
    key: Callable[[RecordT], Hashable],
    value: Callable[[RecordT], Decimal | None],
) -> Selection[RecordT]:
    selection: Selection[RecordT] = Selection(cutoff=cutoff)
    groups: dict[Hashable, list[RecordT]] = defaultdict(list)
    for record in records:
        if record.filing_date > cutoff:
            selection.excluded_after_cutoff += 1  # not public yet at the cutoff
        else:
            groups[key(record)].append(record)

    for group_key, group in groups.items():
        group.sort(key=lambda r: (r.filing_date, r.accession_number or ""))
        latest_date = group[-1].filing_date
        latest = [r for r in group if r.filing_date == latest_date]
        if len({value(r) for r in latest}) > 1:
            selection.conflicts.append(
                UnresolvedConflict(
                    group_key, latest_date, tuple((r.accession_number, value(r)) for r in latest)
                )
            )
            continue

        chosen = latest[-1]
        seen: set[Decimal | None] = set()
        for earlier in group:
            if earlier.filing_date < latest_date and value(earlier) != value(chosen):
                if value(earlier) not in seen:
                    seen.add(value(earlier))
                    selection.revisions.append(
                        Revision(
                            group_key,
                            value(earlier),
                            earlier.accession_number,
                            value(chosen),
                            chosen.accession_number,
                        )
                    )
        selection.selected.append(chosen)
    return selection


def select_facts_as_of(facts: Sequence[FinancialFact], cutoff: date) -> Selection[FinancialFact]:
    return _select(
        facts,
        cutoff,
        key=lambda f: (f.company_id, f.metric, f.period_start, f.period_end),
        value=lambda f: f.value,
    )


def select_maturities_as_of(
    entries: Sequence[DebtMaturityEntry], cutoff: date
) -> Selection[DebtMaturityEntry]:
    return _select(
        entries,
        cutoff,
        key=lambda e: (e.company_id, e.as_of_date, e.bucket),
        value=lambda e: e.principal,
    )


def annual_periods_only(facts: Sequence[FinancialFact]) -> list[FinancialFact]:
    """Keep balance-sheet facts and full-year flows; drop quarterly and YTD flows.

    The Phase 3 metrics compare annual flows (EBITDA, interest) with
    balance-sheet amounts. A 3-month or 9-month flow would understate them.
    """
    kept = []
    for fact in facts:
        if fact.definition.period_type == PeriodType.INSTANT:
            kept.append(fact)
            continue
        assert fact.period_start is not None  # guaranteed by FinancialFact validation
        days = (fact.period_end - fact.period_start).days
        if ANNUAL_MIN_DAYS <= days <= ANNUAL_MAX_DAYS:
            kept.append(fact)
    return kept
