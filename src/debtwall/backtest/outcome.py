"""Compare a finished backtest with the later outcome. Never a model input.

This module is used only AFTER run_backtest has produced its result. Its
wording is deliberately careful: a flag raised before a bankruptcy shows that
warning indicators were visible in public data; it does not show that the
model "predicted" the bankruptcy (one case, no base rate, possible
hindsight in how the rules were designed).
"""

import tomllib
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from pathlib import Path

from debtwall.backtest.runner import BacktestResult
from debtwall.risk.rules import Dimension, RiskLabel


class OutcomeError(ValueError):
    """The outcome record is inconsistent with the backtest."""


@dataclass(frozen=True)
class Outcome:
    company_id: str
    event: str
    event_date: date
    validation_status: str
    source: str


def load_outcome(path: Path) -> Outcome:
    o = tomllib.loads(path.read_text(encoding="utf-8"))["outcome"]
    return Outcome(o["company_id"], o["event"], o["event_date"],
                   o.get("validation_status", "unverified"), o.get("source", ""))


class Captured(StrEnum):
    YES = "captured"
    PARTIAL = "partly captured"
    ASSUMED = "assumption only"
    NO = "not captured"


@dataclass(frozen=True)
class FactorCheck:
    factor: str
    status: Captured
    how: str


# What the model can and cannot see. Methodology, not company data.
FACTOR_CHECKLIST: tuple[FactorCheck, ...] = (
    FactorCheck("Debt maturities vs liquidity", Captured.YES,
                "Liquidity dimension and adverse-scenario funding gap."),
    FactorCheck("Cost of refinancing at market rates", Captured.YES,
                "Stressed interest coverage (benchmark + assumed spread)."),
    FactorCheck("Leverage", Captured.PARTIAL,
                "Borrowings / EBITDA; lease liabilities are shown but excluded from the rule."),
    FactorCheck("Aircraft lease obligations", Captured.PARTIAL,
                "Lease payments displayed separately; not part of any rule or stress."),
    FactorCheck("Recent cash burn (quarters after the last annual report)", Captured.NO,
                "Only annual figures are used (no LTM), so the latest results may be up to a "
                "year old at the cutoff."),
    FactorCheck("Operating disruptions (fleet groundings, capacity cuts)", Captured.NO,
                "Not in financial statements until they hit earnings."),
    FactorCheck("Strategic events (mergers, asset sales, equity raises)", Captured.NO,
                "Qualitative; outside the rules."),
    FactorCheck("Covenants and minimum-liquidity requirements", Captured.NO,
                "Not extracted from debt agreements; cash buffer defaults to 0."),
    FactorCheck("Lender and lessor willingness to refinance", Captured.ASSUMED,
                "Only through the assumed refinance share in the adverse scenario."),
    FactorCheck("Collateral and security of specific debt", Captured.NO,
                "Security type is stored for instruments but not used by the rules."),
)


@dataclass(frozen=True)
class Comparison:
    outcome: Outcome
    label: RiskLabel
    flagged: tuple[tuple[Dimension, RiskLabel, str], ...]
    lead_time_days: int
    statement: str
    factors: tuple[FactorCheck, ...]
    caveats: tuple[str, ...]


def compare_with_outcome(result: BacktestResult, outcome: Outcome) -> Comparison:
    spec = result.spec
    if outcome.company_id != spec.company_id:
        raise OutcomeError("outcome is for a different company")
    if outcome.event_date <= spec.cutoff:
        raise OutcomeError("the event is not after the cutoff: it would be known information")

    a = result.analysis.assessment
    lead = (outcome.event_date - spec.cutoff).days
    flagged = tuple((d.dimension, d.label, d.driver) for d in a.flagged)
    if a.label == RiskLabel.AT_RISK:
        statement = (f"The screen raised an At-risk flag on public information as of "
                     f"{spec.cutoff}, {lead} days before the {outcome.event.lower()} on "
                     f"{outcome.event_date}. Warning indicators were visible in public data; "
                     "this is not evidence that the model predicted the event.")
    elif a.label == RiskLabel.WATCH:
        statement = (f"The screen raised only a Watch flag at {spec.cutoff}, {lead} days before "
                     f"the {outcome.event.lower()}. Partial warning: examine which factors "
                     "the rules could not see.")
    elif a.label == RiskLabel.INSUFFICIENT_DATA:
        statement = ("The screen could not assess the company at the cutoff (insufficient "
                     "data). This is neither a hit nor a miss: complete the inputs first.")
    else:
        statement = (f"The screen raised no flag at {spec.cutoff}, {lead} days before the "
                     f"{outcome.event.lower()}: a missed warning. Use the factor checklist to "
                     "examine why.")

    caveats = [
        "One company is an anecdote, not a validation: there is no base rate of how many "
        "flagged airlines did NOT fail (false positives).",
        "Thresholds were set before the backtest and not tuned to this outcome; any later "
        "change must be disclosed.",
        f"Outcome record is {outcome.validation_status}: {outcome.source}",
    ]
    if not result.is_valid:
        caveats.insert(0, "INVALID RUN: illustrative benchmarks were used.")
    return Comparison(outcome, a.label, flagged, lead, statement, FACTOR_CHECKLIST,
                      tuple(caveats))
