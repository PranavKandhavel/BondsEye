"""Refinancing scenarios and the indicative refinancing rate.

    Indicative refinancing rate = (benchmark + benchmark shift) + credit spread

- benchmark: observed (FRED) or illustrative, with its source and date
- benchmark shift: a scenario assumption ("what if Treasuries rise 1%?")
- credit spread: an assumption about the company, with a stated basis

Spreads and shifts are in basis points (bps): 1 bp = 0.01 percentage point,
so 450 bps = 4.50%. Rates are in percent: 4.25 means 4.25% per year.
"""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from pathlib import Path

from debtwall.rates.benchmarks import BenchmarkSelection, get_benchmark_series

BPS_PER_PERCENT = Decimal(100)
DEFAULT_SCENARIO_FILE = Path(__file__).parents[3] / "config" / "refinancing_scenarios.toml"


def bps_to_percent(bps: Decimal) -> Decimal:
    return bps / BPS_PER_PERCENT


class SpreadBasis(StrEnum):
    """Where a spread number came from. Shown next to every scenario result."""

    # A judgement, documented with a rationale. The default, and the weakest.
    ANALYST_ASSUMPTION = "analyst_assumption"
    # Read from a market index on a date (e.g. ICE BofA B-rated OAS).
    MARKET_INDEX_REFERENCE = "market_index_reference"
    # From the company's own recent borrowing (e.g. a new bond's yield).
    COMPANY_EVIDENCE = "company_evidence"


class ScenarioConfigError(ValueError):
    """The scenario configuration is incomplete or inconsistent."""


@dataclass(frozen=True)
class SpreadAssumption:
    spread_bps: Decimal
    basis: SpreadBasis
    rationale: str
    evidence: str = ""  # source citation; required unless an analyst assumption

    def __post_init__(self) -> None:
        if self.spread_bps < 0:
            raise ScenarioConfigError("a credit spread over Treasuries cannot be negative here")
        if not self.rationale.strip():
            raise ScenarioConfigError("every spread needs a rationale")
        if self.basis != SpreadBasis.ANALYST_ASSUMPTION and not self.evidence.strip():
            raise ScenarioConfigError(
                f"a {self.basis} spread must cite its evidence (source and date)"
            )


@dataclass(frozen=True)
class RateScenario:
    name: str
    description: str
    # Parallel move applied to every benchmark, including SOFR on floating debt.
    benchmark_shift_bps: Decimal
    spread: SpreadAssumption
    # Share (0..1) of maturing principal that lenders are assumed willing to
    # refinance. The rest must be repaid from liquidity. This is refinancing
    # AVAILABILITY, separate from refinancing COST (the rate).
    refinance_share: Decimal

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ScenarioConfigError("scenario name must not be empty")
        if not Decimal(0) <= self.refinance_share <= Decimal(1):
            raise ScenarioConfigError("refinance_share must be between 0 and 1")


@dataclass(frozen=True)
class ScenarioSet:
    """All scenarios plus benchmark choices, as loaded from configuration."""

    fixed_rate_benchmark: str  # tenor of the assumed new debt, e.g. DGS5
    floating_rate_benchmark: str  # what existing floating debt resets against
    max_staleness_days: int
    scenarios: dict[str, RateScenario]
    # (company_id, scenario name) -> company-specific spread
    company_spreads: dict[tuple[str, str], SpreadAssumption]

    def scenario_for(self, company_id: str, name: str) -> RateScenario:
        """The named scenario, with the company's own spread if one is configured."""
        if name not in self.scenarios:
            raise ScenarioConfigError(f"unknown scenario {name!r}; have {sorted(self.scenarios)}")
        base = self.scenarios[name]
        override = self.company_spreads.get((company_id, name))
        if override is None:
            return base
        return RateScenario(
            base.name, base.description, base.benchmark_shift_bps, override, base.refinance_share
        )


@dataclass(frozen=True)
class ScenarioRate:
    """An indicative refinancing rate and every component that produced it."""

    scenario_name: str
    benchmark_series_id: str
    benchmark_observation_date: str
    benchmark_source: str
    observed_benchmark_percent: Decimal
    benchmark_shift_bps: Decimal
    stressed_benchmark_percent: Decimal
    spread_bps: Decimal
    spread_basis: SpreadBasis
    rate_percent: Decimal
    formula: str
    warnings: tuple[str, ...]


def stressed_benchmark(selection: BenchmarkSelection, shift_bps: Decimal) -> Decimal:
    """Observed benchmark plus the scenario shift, in percent.

    A negative result is refused rather than floored at zero: flooring would
    silently change the scenario the analyst asked for.
    """
    value = selection.value_percent + bps_to_percent(shift_bps)
    if value < 0:
        raise ScenarioConfigError(
            f"{selection.series.series_id} {selection.value_percent}% shifted by {shift_bps} bps "
            "is negative; choose a smaller downward shift"
        )
    return value


def indicative_refinancing_rate(
    selection: BenchmarkSelection, scenario: RateScenario
) -> ScenarioRate:
    """(benchmark + shift) + spread, for NEW fixed-rate debt replacing maturities."""
    benchmark = stressed_benchmark(selection, scenario.benchmark_shift_bps)
    rate = benchmark + bps_to_percent(scenario.spread.spread_bps)
    warnings = list(selection.warnings)
    if scenario.spread.basis == SpreadBasis.ANALYST_ASSUMPTION:
        warnings.append("credit spread is an analyst assumption, not an observed company spread")
    return ScenarioRate(
        scenario_name=scenario.name,
        benchmark_series_id=selection.series.series_id,
        benchmark_observation_date=selection.observation.observation_date.isoformat(),
        benchmark_source=selection.observation.source_url,
        observed_benchmark_percent=selection.value_percent,
        benchmark_shift_bps=scenario.benchmark_shift_bps,
        stressed_benchmark_percent=benchmark,
        spread_bps=scenario.spread.spread_bps,
        spread_basis=scenario.spread.basis,
        rate_percent=rate,
        formula="(benchmark + benchmark shift) + credit spread",
        warnings=tuple(warnings),
    )


# --- Loading from TOML -------------------------------------------------------


def _spread(table: dict, where: str) -> SpreadAssumption:
    try:
        return SpreadAssumption(
            spread_bps=Decimal(str(table["spread_bps"])),
            basis=SpreadBasis(table.get("basis", SpreadBasis.ANALYST_ASSUMPTION)),
            rationale=table.get("rationale", ""),
            evidence=table.get("evidence", ""),
        )
    except KeyError as exc:
        raise ScenarioConfigError(f"{where}: missing {exc}") from exc


def load_scenario_set(path: Path = DEFAULT_SCENARIO_FILE) -> ScenarioSet:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    try:
        bench = data["benchmark"]
        fixed, floating = bench["fixed_rate_series"], bench["floating_rate_series"]
        staleness = int(bench.get("max_staleness_days", 7))
        rows = data["scenarios"]
    except KeyError as exc:
        raise ScenarioConfigError(f"{path.name}: missing {exc}") from exc
    get_benchmark_series(fixed)  # fail early on an unknown or unsuitable series
    get_benchmark_series(floating)

    scenarios: dict[str, RateScenario] = {}
    for row in rows:
        name = row.get("name", "")
        if name in scenarios:
            raise ScenarioConfigError(f"duplicate scenario {name!r}")
        try:
            scenarios[name] = RateScenario(
                name=name,
                description=row.get("description", ""),
                benchmark_shift_bps=Decimal(str(row["benchmark_shift_bps"])),
                spread=_spread(row, f"scenario {name!r}"),
                refinance_share=Decimal(str(row["refinance_share"])),
            )
        except KeyError as exc:
            raise ScenarioConfigError(f"scenario {name!r}: missing {exc}") from exc

    company_spreads: dict[tuple[str, str], SpreadAssumption] = {}
    for row in data.get("company_spreads", []):
        key = (row.get("company_id", ""), row.get("scenario", ""))
        if key[1] not in scenarios:
            raise ScenarioConfigError(f"company spread for unknown scenario {key[1]!r}")
        if key in company_spreads:
            raise ScenarioConfigError(f"duplicate company spread {key}")
        company_spreads[key] = _spread(row, f"company spread {key}")

    return ScenarioSet(fixed, floating, staleness, scenarios, company_spreads)
