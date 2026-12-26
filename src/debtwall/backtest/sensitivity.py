"""Robustness checks: does the backtest label survive reasonable changes?

If a label flips with a small change to one threshold or the assumed spread,
the result depends on that assumption, and must be reported that way.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from debtwall.analysis import CompanyAnalysis
from debtwall.rates.scenarios import ScenarioSet
from debtwall.risk.assessment import assess_company
from debtwall.risk.config import HigherIsWorse, LowerIsWorse, RiskConfig
from debtwall.risk.rules import RiskLabel


@dataclass(frozen=True)
class SensitivityRow:
    setting: str
    label: RiskLabel
    flagged: tuple[str, ...]


def _scale_lower(t: LowerIsWorse, s: Decimal) -> LowerIsWorse:
    return replace(t, at_risk_below=None if t.at_risk_below is None else t.at_risk_below * s,
                   watch_below=None if t.watch_below is None else t.watch_below * s)


def _scale_higher(t: HigherIsWorse, s: Decimal) -> HigherIsWorse:
    return replace(t, at_risk_above=None if t.at_risk_above is None else t.at_risk_above / s,
                   watch_above=None if t.watch_above is None else t.watch_above / s)


def scale_thresholds(config: RiskConfig, strictness: Decimal) -> RiskConfig:
    """strictness > 1 = stricter (flags more); < 1 = looser.

    "Lower is worse" thresholds are multiplied, "higher is worse" divided.
    The funding-gap threshold of 0 is unchanged by scaling (0 x s = 0); vary
    the cash buffer separately.
    """
    if strictness <= 0:
        raise ValueError("strictness must be positive")
    return replace(
        config,
        liquidity=_scale_lower(config.liquidity, strictness),
        stressed_coverage=_scale_lower(config.stressed_coverage, strictness),
        funding_gap=_scale_lower(config.funding_gap, strictness),
        leverage=_scale_higher(config.leverage, strictness),
        concentration=_scale_higher(config.concentration, strictness),
    )


def _row(setting: str, analysis: CompanyAnalysis, config: RiskConfig) -> SensitivityRow:
    a = assess_company(analysis.company_id, analysis.as_of_date, analysis.metrics,
                       analysis.stress, config)
    return SensitivityRow(setting, a.label, tuple(d.dimension.value for d in a.flagged))


def threshold_sensitivity(
    analysis: CompanyAnalysis, config: RiskConfig,
    strictness: Sequence[Decimal] = (Decimal("0.8"), Decimal("1"), Decimal("1.2")),
) -> list[SensitivityRow]:
    """Re-label with all thresholds scaled together (results reused, no re-run)."""
    return [_row(f"thresholds x{s} strictness", analysis, scale_thresholds(config, s))
            for s in strictness]


def buffer_sensitivity(
    analysis: CompanyAnalysis, config: RiskConfig, buffers_usd_m: Sequence[Decimal],
) -> list[SensitivityRow]:
    return [_row(f"cash buffer {b} USD m", analysis, replace(config, minimum_cash_buffer=b))
            for b in buffers_usd_m]


def spread_sensitivity(
    rerun: Callable[[ScenarioSet], CompanyAnalysis],
    scenario_set: ScenarioSet,
    scenario_name: str,
    spreads_bps: Sequence[Decimal],
) -> list[SensitivityRow]:
    """Re-run the whole analysis with a different spread in one scenario."""
    from debtwall.analysis import with_scenario_changes

    rows = []
    for spread in spreads_bps:
        a = rerun(with_scenario_changes(scenario_set, scenario_name, spread_bps=spread))
        rows.append(SensitivityRow(f"{scenario_name} spread {spread} bps", a.assessment.label,
                                   tuple(d.dimension.value for d in a.assessment.flagged)))
    return rows


def is_stable(rows: Sequence[SensitivityRow]) -> bool:
    return len({r.label for r in rows}) <= 1
