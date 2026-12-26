"""Orchestration: run metrics -> scenario rates -> stress -> risk for each company.

The dashboard and the reports call ONLY this module. They display results;
they never calculate. That keeps every financial formula testable without
a UI (CLAUDE.md: "Do not hide financial calculations inside dashboard code").
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.ingestion.fred_observations import illustrative_observation
from debtwall.metrics.inputs import CompanyInputs, build_company_inputs
from debtwall.metrics.report import MetricsConfig, compute_company_metrics
from debtwall.metrics.result import MetricResult
from debtwall.models.debt import (
    BUCKET_ORDER,
    CreditFacility,
    DebtInstrument,
    DebtMaturityEntry,
    LeaseMaturityEntry,
    MaturityBucket,
)
from debtwall.normalization.units import NormalizedFact, normalize_fact, to_usd_millions
from debtwall.rates.benchmarks import BenchmarkSelection, select_benchmark
from debtwall.rates.scenarios import (
    RateScenario,
    ScenarioRate,
    ScenarioSet,
    indicative_refinancing_rate,
)
from debtwall.risk.assessment import CompanyAssessment, assess_company
from debtwall.risk.config import RiskConfig
from debtwall.stress_testing.engine import (
    StressResult,
    assumptions_from_scenario,
    stress_instruments,
    stress_schedule,
)
from debtwall.stress_testing.sensitivity import (
    BreakEven,
    SensitivityPoint,
    break_even_refinancing_rate,
    sensitivity_grid,
)

SAMPLE_DIR = Path(__file__).parents[2] / "data" / "sample"
SENSITIVITY_SHIFTS_BPS = tuple(Decimal(s) for s in (-50, 0, 100, 200))
SENSITIVITY_SPREADS_BPS = tuple(Decimal(s) for s in (300, 450, 600, 750, 900))
BREAK_EVEN_TARGET = Decimal("1.5")


@dataclass(frozen=True)
class Dataset:
    name: str
    as_of_date: date
    facts: tuple[NormalizedFact, ...]
    maturities: tuple[DebtMaturityEntry, ...]
    instruments: tuple[DebtInstrument, ...]
    # None = facility data not collected (insufficient data); () = none exist.
    facilities: tuple[CreditFacility, ...] | None
    lease_maturities: tuple[LeaseMaturityEntry, ...]
    is_fictional: bool
    note: str

    @property
    def company_ids(self) -> list[str]:
        return sorted({nf.fact.company_id for nf in self.facts})


def load_sample_dataset(folder: Path = SAMPLE_DIR) -> Dataset:
    return Dataset(
        name="Fictional sample (Alpha Air, Beta Airways)",
        as_of_date=date(2025, 12, 31),
        facts=tuple(normalize_fact(f) for f in
                    load_facts_from_csv(folder / "fictional_airlines_fy2025.csv")),
        maturities=tuple(load_records_from_csv(folder / "debt_maturities_fy2025.csv",
                                               DebtMaturityEntry)),
        instruments=tuple(load_records_from_csv(folder / "debt_instruments_fy2025.csv",
                                                DebtInstrument)),
        facilities=tuple(load_records_from_csv(folder / "credit_facilities_fy2025.csv",
                                               CreditFacility)),
        lease_maturities=tuple(load_records_from_csv(folder / "lease_maturities_fy2025.csv",
                                                     LeaseMaturityEntry)),
        is_fictional=True,
        note="Illustrative fictional data, manually entered. Not real companies.",
    )


@dataclass(frozen=True)
class MarketInputs:
    fixed: BenchmarkSelection     # benchmark for new fixed-rate debt (e.g. DGS5)
    floating: BenchmarkSelection  # benchmark existing floating debt resets on (e.g. SOFR)


def illustrative_market_inputs(
    scenario_set: ScenarioSet, as_of: date, fixed_percent: Decimal, floating_percent: Decimal
) -> MarketInputs:
    """Hand-entered benchmark values, flagged ILLUSTRATIVE in every result."""
    fixed_id, floating_id = scenario_set.fixed_rate_benchmark, scenario_set.floating_rate_benchmark
    return MarketInputs(
        fixed=select_benchmark([illustrative_observation(fixed_id, as_of, fixed_percent)],
                               fixed_id, as_of),
        floating=select_benchmark([illustrative_observation(floating_id, as_of, floating_percent)],
                                  floating_id, as_of),
    )


def with_scenario_changes(
    scenario_set: ScenarioSet, name: str, *, benchmark_shift_bps: Decimal | None = None,
    spread_bps: Decimal | None = None, refinance_share: Decimal | None = None,
) -> ScenarioSet:
    """Copy of the scenario set with one scenario's assumptions changed (dashboard controls)."""
    old = scenario_set.scenarios[name]
    new = RateScenario(
        name=old.name,
        description=old.description,
        benchmark_shift_bps=old.benchmark_shift_bps if benchmark_shift_bps is None
        else benchmark_shift_bps,
        spread=old.spread if spread_bps is None else replace(
            old.spread, spread_bps=spread_bps,
            rationale=f"{old.spread.rationale} [changed by analyst in the dashboard]"),
        refinance_share=old.refinance_share if refinance_share is None else refinance_share,
    )
    return replace(scenario_set, scenarios={**scenario_set.scenarios, name: new})


@dataclass(frozen=True)
class CompanyAnalysis:
    company_id: str
    company_name: str
    as_of_date: date
    filing_dates: tuple[date, ...]
    sources: tuple[str, ...]
    inputs: CompanyInputs
    metrics: dict[str, MetricResult]
    scenario_rates: dict[str, ScenarioRate]
    stress: dict[str, StressResult]
    assessment: CompanyAssessment
    sensitivity: tuple[SensitivityPoint, ...]
    sensitivity_scenario: str
    break_even: BreakEven
    debt_schedule: dict[MaturityBucket, Decimal | None] | None   # USD m, face
    lease_schedule: dict[MaturityBucket, Decimal | None] | None  # USD m, undiscounted
    stress_method: str
    is_fictional: bool
    market: MarketInputs


def _lease_schedule(dataset: Dataset, company_id: str) -> dict[MaturityBucket, Decimal | None] | None:
    rows = [e for e in dataset.lease_maturities
            if e.company_id == company_id and e.as_of_date == dataset.as_of_date]
    if not rows:
        return None
    schedule: dict[MaturityBucket, Decimal | None] = {}
    for bucket in BUCKET_ORDER:
        values = [e for e in rows if e.bucket == bucket]
        if not values or any(e.undiscounted_payment is None for e in values):
            schedule[bucket] = None  # missing stays missing
        else:
            # Operating + finance lease payments for the bucket.
            schedule[bucket] = sum((to_usd_millions(e.undiscounted_payment, e.scale, e.currency)
                                    for e in values if e.undiscounted_payment is not None),
                                   Decimal(0))
    return schedule


def analyse_company(
    dataset: Dataset,
    company_id: str,
    market: MarketInputs,
    scenario_set: ScenarioSet,
    risk_config: RiskConfig,
    metrics_config: MetricsConfig = MetricsConfig(),
) -> CompanyAnalysis:
    as_of = dataset.as_of_date
    inputs = build_company_inputs(
        list(dataset.facts), company_id, as_of, list(dataset.maturities),
        None if dataset.facilities is None else list(dataset.facilities))
    metrics = compute_company_metrics(inputs, metrics_config)
    liquidity = metrics["available_liquidity"].value
    has_instruments = any(i.company_id == company_id and i.as_of_date == as_of
                          for i in dataset.instruments)

    def run(assumptions):  # one stress run with this company's data bound
        if has_instruments:
            return stress_instruments(company_id, as_of, list(dataset.instruments), assumptions,
                                      inputs.interest_expense, inputs.operating_income,
                                      liquidity, inputs.short_term_borrowings)
        return stress_schedule(company_id, as_of, inputs.maturity_schedule,
                               inputs.short_term_borrowings, metrics["total_borrowings"].value,
                               assumptions, inputs.interest_expense, inputs.operating_income,
                               liquidity)

    rates: dict[str, ScenarioRate] = {}
    stress: dict[str, StressResult] = {}
    for name in scenario_set.scenarios:
        scenario = scenario_set.scenario_for(company_id, name)
        rates[name] = indicative_refinancing_rate(market.fixed, scenario)
        stress[name] = run(assumptions_from_scenario(scenario, rates[name], market.floating,
                                                     metrics_config.horizon_years))

    sens_name = risk_config.stressed_coverage_scenario
    base_assumptions = stress[sens_name].assumptions
    grid = sensitivity_grid(run, base_assumptions, market.fixed.value_percent,
                            SENSITIVITY_SHIFTS_BPS, SENSITIVITY_SPREADS_BPS)
    own_facts = [nf.fact for nf in dataset.facts if nf.fact.company_id == company_id]
    return CompanyAnalysis(
        company_id=company_id,
        company_name=own_facts[0].company_name if own_facts else company_id,
        as_of_date=as_of,
        filing_dates=tuple(sorted({f.filing_date for f in own_facts})),
        sources=tuple(sorted({f.source for f in own_facts})),
        inputs=inputs,
        metrics=metrics,
        scenario_rates=rates,
        stress=stress,
        assessment=assess_company(company_id, as_of, metrics, stress, risk_config),
        sensitivity=tuple(grid),
        sensitivity_scenario=sens_name,
        break_even=break_even_refinancing_rate(stress[sens_name], BREAK_EVEN_TARGET),
        debt_schedule=inputs.maturity_schedule,
        lease_schedule=_lease_schedule(dataset, company_id),
        stress_method=stress[sens_name].method,
        is_fictional=dataset.is_fictional,
        market=market,
    )


def analyse_all(
    dataset: Dataset, market: MarketInputs, scenario_set: ScenarioSet, risk_config: RiskConfig,
    metrics_config: MetricsConfig = MetricsConfig(), company_ids: Sequence[str] | None = None,
) -> list[CompanyAnalysis]:
    ids = dataset.company_ids if company_ids is None else list(company_ids)
    return [analyse_company(dataset, cid, market, scenario_set, risk_config, metrics_config)
            for cid in ids]
