"""Refinancing stress test: what happens to interest cost and coverage if
maturing debt must be refinanced under a scenario?

Core idea, per instrument (all amounts USD millions, annual run-rate):

    maturing M   = principal repaid in years 1..H (H = horizon)
    refinanced   = M x refinance_share            (new debt at the scenario rate)
    repaid       = M - refinanced                 (paid from liquidity: no new debt)
    remaining R  = principal - M                  (stays outstanding on its own terms)

    current interest  = principal x current rate
    stressed interest = R x stressed existing rate + refinanced x new debt rate

    incremental = stressed - current
                = refinancing effect        refinanced x (new rate - current rate)
                + floating repricing effect R x (stressed existing rate - current rate)
                + repayment effect          - repaid x current rate

The three effects always add up to the incremental interest (tested).

Stressed interest EXPENSE = REPORTED interest expense + incremental interest.
We add the change to the reported figure rather than replacing it with our
own coupon calculation, because reported interest expense also contains
items the instrument list does not (amortized fees and discounts, finance-
lease interest, capitalized interest). That keeps the interest definition
consistent with the Phase 3 interest coverage ratio (gross interest expense).

This is an annualized run-rate, not a forecast of next year's income
statement: it assumes all refinancing has already happened. See
docs/methodology.md section 10.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal

from debtwall.metrics.coverage import interest_coverage
from debtwall.metrics.result import (
    MetricResult,
    MetricStatus,
    MetricUnit,
    calculated,
    insufficient_data,
    not_meaningful,
)
from debtwall.models.debt import BUCKET_ORDER, DebtInstrument, MaturityBucket, RateType
from debtwall.normalization.units import to_usd_millions
from debtwall.rates.benchmarks import BenchmarkSelection
from debtwall.rates.scenarios import RateScenario, ScenarioRate, bps_to_percent

HUNDRED = Decimal(100)
MIN_HORIZON_YEARS, MAX_HORIZON_YEARS = 1, 5
# Instrument-level interest that differs from reported interest by more than
# this share is flagged: the instrument list may be incomplete.
RECONCILIATION_TOLERANCE = Decimal("0.20")


class StressMethod:
    INSTRUMENT_LEVEL = "instrument_level"
    SCHEDULE_LEVEL = "schedule_level"


@dataclass(frozen=True)
class StressAssumptions:
    """Every assumption a stress result depends on. Reported with the result."""

    scenario_name: str
    new_debt_rate_percent: Decimal       # indicative refinancing rate (Phase 5)
    benchmark_shift_bps: Decimal         # also moves floating-rate benchmarks
    refinance_share: Decimal             # 0..1, refinancing availability
    horizon_years: int
    # Current floating benchmark (e.g. SOFR). None = not available.
    floating_benchmark_percent: Decimal | None
    floating_benchmark_label: str = ""
    rate_detail: ScenarioRate | None = None  # provenance of the new debt rate

    def __post_init__(self) -> None:
        if not MIN_HORIZON_YEARS <= self.horizon_years <= MAX_HORIZON_YEARS:
            raise ValueError(f"horizon_years must be {MIN_HORIZON_YEARS}..{MAX_HORIZON_YEARS}")
        if not Decimal(0) <= self.refinance_share <= Decimal(1):
            raise ValueError("refinance_share must be between 0 and 1")
        if self.new_debt_rate_percent < 0:
            raise ValueError("new_debt_rate_percent must not be negative")


def assumptions_from_scenario(
    scenario: RateScenario,
    scenario_rate: ScenarioRate,
    floating_benchmark: BenchmarkSelection | None,
    horizon_years: int = 1,
) -> StressAssumptions:
    """Bridge from Phase 5 objects to the engine's plain inputs."""
    return StressAssumptions(
        scenario_name=scenario.name,
        new_debt_rate_percent=scenario_rate.rate_percent,
        benchmark_shift_bps=scenario.benchmark_shift_bps,
        refinance_share=scenario.refinance_share,
        horizon_years=horizon_years,
        floating_benchmark_percent=(
            None if floating_benchmark is None else floating_benchmark.value_percent
        ),
        floating_benchmark_label=(
            "" if floating_benchmark is None
            else f"{floating_benchmark.series.series_id} {floating_benchmark.observation.observation_date}"
        ),
        rate_detail=scenario_rate,
    )


@dataclass(frozen=True)
class InstrumentStress:
    """One debt line under the scenario. Amounts USD millions, rates percent."""

    instrument_id: str
    name: str
    rate_type: str
    principal: Decimal
    maturing_in_horizon: Decimal
    refinanced: Decimal
    repaid_from_liquidity: Decimal
    remaining: Decimal
    current_rate_percent: Decimal
    stressed_existing_rate_percent: Decimal
    new_debt_rate_percent: Decimal
    current_interest: Decimal
    stressed_interest: Decimal
    refinancing_effect: Decimal
    floating_repricing_effect: Decimal
    repayment_effect: Decimal

    @property
    def incremental_interest(self) -> Decimal:
        return self.stressed_interest - self.current_interest


@dataclass(frozen=True)
class StressResult:
    company_id: str
    as_of_date: date
    method: str
    status: MetricStatus
    explanation: str
    assumptions: StressAssumptions
    lines: tuple[InstrumentStress, ...] = ()
    # Totals (USD millions). None when the result is insufficient data.
    principal_total: Decimal | None = None
    maturing_total: Decimal | None = None
    refinanced_total: Decimal | None = None
    repaid_from_liquidity_total: Decimal | None = None
    current_interest_run_rate: Decimal | None = None
    stressed_interest_run_rate: Decimal | None = None
    refinancing_effect: Decimal | None = None
    floating_repricing_effect: Decimal | None = None
    repayment_effect: Decimal | None = None
    incremental_interest: Decimal | None = None
    reported_interest_expense: Decimal | None = None
    stressed_interest_expense: Decimal | None = None
    ebit: Decimal | None = None
    metrics: dict[str, MetricResult] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()


def _pct(amount: Decimal, rate_percent: Decimal) -> Decimal:
    return amount * rate_percent / HUNDRED


def _maturing(repayments: dict[MaturityBucket, Decimal], horizon_years: int) -> Decimal:
    return sum((repayments[b] for b in BUCKET_ORDER[:horizon_years]), Decimal(0))


def _stress_line(
    instrument_id: str,
    name: str,
    rate_type: str,
    principal: Decimal,
    maturing: Decimal,
    current_rate: Decimal,
    stressed_existing_rate: Decimal,
    a: StressAssumptions,
) -> InstrumentStress:
    refinanced = maturing * a.refinance_share
    repaid = maturing - refinanced
    remaining = principal - maturing
    current_interest = _pct(principal, current_rate)
    stressed_interest = _pct(remaining, stressed_existing_rate) + _pct(
        refinanced, a.new_debt_rate_percent
    )
    return InstrumentStress(
        instrument_id=instrument_id,
        name=name,
        rate_type=rate_type,
        principal=principal,
        maturing_in_horizon=maturing,
        refinanced=refinanced,
        repaid_from_liquidity=repaid,
        remaining=remaining,
        current_rate_percent=current_rate,
        stressed_existing_rate_percent=stressed_existing_rate,
        new_debt_rate_percent=a.new_debt_rate_percent,
        current_interest=current_interest,
        stressed_interest=stressed_interest,
        refinancing_effect=_pct(refinanced, a.new_debt_rate_percent - current_rate),
        floating_repricing_effect=_pct(remaining, stressed_existing_rate - current_rate),
        repayment_effect=-_pct(repaid, current_rate),
    )


def _insufficient(
    company_id: str, as_of_date: date, method: str, a: StressAssumptions, why: str,
    warnings: Sequence[str] = (),
) -> StressResult:
    return StressResult(
        company_id, as_of_date, method, MetricStatus.INSUFFICIENT_DATA, why, a,
        warnings=tuple(warnings),
    )


def _finish(
    company_id: str,
    as_of_date: date,
    method: str,
    a: StressAssumptions,
    lines: tuple[InstrumentStress, ...],
    reported_interest_expense: Decimal | None,
    ebit: Decimal | None,
    available_liquidity: Decimal | None,
    warnings: list[str],
) -> StressResult:
    def total(attr: str) -> Decimal:
        return sum((getattr(line, attr) for line in lines), Decimal(0))

    incremental = total("stressed_interest") - total("current_interest")
    stressed_expense = (
        None if reported_interest_expense is None else reported_interest_expense + incremental
    )
    repaid_total = total("repaid_from_liquidity")

    baseline = interest_coverage(ebit, reported_interest_expense)
    stressed_formula = "EBIT / (reported gross interest expense + incremental interest)"
    if ebit is not None and stressed_expense is not None and stressed_expense > 0 and ebit <= 0:
        # With an operating loss the ratio moves the WRONG way under stress:
        # -50/180 = -0.28x, but -50/250 = -0.20x looks "better" although more
        # interest is owed. So it cannot rank scenarios; use the shortfall below.
        stressed = not_meaningful(
            "stressed_interest_coverage", MetricUnit.TIMES, stressed_formula,
            {"ebit": ebit, "stressed_interest_expense": stressed_expense},
            "operating loss: the ratio rises as interest rises, so it cannot rank stress; "
            "see ebit_minus_stressed_interest",
        )
    else:
        stressed = replace(
            interest_coverage(ebit, stressed_expense),
            name="stressed_interest_coverage",
            formula=stressed_formula,
        )
    shortfall_inputs = {"ebit": ebit, "stressed_interest_expense": stressed_expense}
    shortfall_formula = "EBIT - stressed interest expense"
    if ebit is None or stressed_expense is None:
        shortfall = insufficient_data("ebit_minus_stressed_interest", MetricUnit.USD_MILLIONS,
                                      shortfall_formula, shortfall_inputs)
    else:
        # Always moves the right way: more interest -> lower (worse) number.
        margin = ebit - stressed_expense
        shortfall = calculated(
            "ebit_minus_stressed_interest", margin, MetricUnit.USD_MILLIONS, shortfall_formula,
            shortfall_inputs,
            warnings=(("operating earnings do not cover stressed interest",) if margin < 0 else ()),
        )
    liquidity_inputs = {
        "available_liquidity": available_liquidity,
        "principal_repaid_from_liquidity": repaid_total,
    }
    if available_liquidity is None:
        liquidity_after = insufficient_data(
            "liquidity_after_repayment", MetricUnit.USD_MILLIONS,
            "available liquidity - principal repaid from liquidity", liquidity_inputs,
        )
    else:
        after = available_liquidity - repaid_total
        liquidity_after = calculated(
            "liquidity_after_repayment", after, MetricUnit.USD_MILLIONS,
            "available liquidity - principal repaid from liquidity", liquidity_inputs,
            warnings=(("liquidity does not cover principal that cannot be refinanced",)
                      if after < 0 else ()),
        )

    return StressResult(
        company_id=company_id,
        as_of_date=as_of_date,
        method=method,
        status=MetricStatus.CALCULATED,
        explanation=f"scenario {a.scenario_name!r}, horizon {a.horizon_years} year(s)",
        assumptions=a,
        lines=lines,
        principal_total=total("principal"),
        maturing_total=total("maturing_in_horizon"),
        refinanced_total=total("refinanced"),
        repaid_from_liquidity_total=repaid_total,
        current_interest_run_rate=total("current_interest"),
        stressed_interest_run_rate=total("stressed_interest"),
        refinancing_effect=total("refinancing_effect"),
        floating_repricing_effect=total("floating_repricing_effect"),
        repayment_effect=total("repayment_effect"),
        incremental_interest=incremental,
        reported_interest_expense=reported_interest_expense,
        stressed_interest_expense=stressed_expense,
        ebit=ebit,
        metrics={m.name: m for m in (baseline, stressed, shortfall, liquidity_after)},
        warnings=tuple(warnings),
    )


def stress_instruments(
    company_id: str,
    as_of_date: date,
    instruments: Sequence[DebtInstrument] | None,
    assumptions: StressAssumptions,
    reported_interest_expense: Decimal | None,
    ebit: Decimal | None,
    available_liquidity: Decimal | None = None,
    short_term_borrowings: Decimal | None = None,
) -> StressResult:
    """Instrument-level stress test. Preferred when instrument terms are known.

    `instruments`: None = not collected (insufficient data); an empty list
    asserts the company has no borrowings. Records for other companies or
    other dates are ignored. All monetary inputs are USD millions.
    """
    a, method = assumptions, StressMethod.INSTRUMENT_LEVEL
    if instruments is None:
        return _insufficient(company_id, as_of_date, method, a, "debt instruments not collected")
    own = [i for i in instruments if i.company_id == company_id and i.as_of_date == as_of_date]

    warnings: list[str] = []
    lines: list[InstrumentStress] = []
    for inst in own:
        principal = to_usd_millions(inst.principal_outstanding, inst.scale, inst.currency)
        repayments = {
            b: to_usd_millions(v, inst.scale, inst.currency) for b, v in inst.repayments.items()
        }
        if inst.rate_type == RateType.FIXED:
            assert inst.fixed_rate_percent is not None
            current = stressed_existing = inst.fixed_rate_percent
        elif inst.rate_type == RateType.FLOATING:
            if a.floating_benchmark_percent is None:
                return _insufficient(
                    company_id, as_of_date, method, a,
                    f"{inst.instrument_id} is floating-rate but no floating benchmark is available",
                )
            assert inst.margin_percent is not None
            if inst.benchmark != "SOFR":
                warnings.append(
                    f"{inst.instrument_id} references {inst.benchmark}; SOFR used as a proxy"
                )
            current = a.floating_benchmark_percent + inst.margin_percent
            # Floating debt reprices with the benchmark even if it is NOT refinanced.
            stressed_existing = current + bps_to_percent(a.benchmark_shift_bps)
            if stressed_existing < 0:
                raise ValueError(f"{inst.instrument_id}: stressed floating rate is negative")
        else:
            return _insufficient(
                company_id, as_of_date, method, a, f"{inst.instrument_id} has an unknown rate type"
            )
        lines.append(_stress_line(
            inst.instrument_id, inst.name, inst.rate_type, principal,
            _maturing(repayments, a.horizon_years), current, stressed_existing, a,
        ))

    if short_term_borrowings:
        warnings.append(
            f"short-term borrowings of {short_term_borrowings} are not in the instrument list "
            "and are not stressed; add them as an instrument to include them"
        )
    if a.rate_detail is not None:
        warnings.extend(a.rate_detail.warnings)
    warnings.append("annual run-rate: assumes all refinancing in the horizon has already happened")

    current_total = sum((line.current_interest for line in lines), Decimal(0))
    if reported_interest_expense and reported_interest_expense > 0:
        gap = abs(current_total - reported_interest_expense) / reported_interest_expense
        if gap > RECONCILIATION_TOLERANCE:
            warnings.append(
                f"instrument-level interest ({current_total:.1f}) differs from reported interest "
                f"expense ({reported_interest_expense:.1f}) by {gap * HUNDRED:.0f}%: the "
                "instrument list may be incomplete, or the reported figure includes other items "
                "(fees, lease interest, capitalized interest)"
            )
    return _finish(company_id, as_of_date, method, a, tuple(lines),
                   reported_interest_expense, ebit, available_liquidity, warnings)


def stress_schedule(
    company_id: str,
    as_of_date: date,
    maturity_schedule: dict[MaturityBucket, Decimal | None] | None,
    short_term_borrowings: Decimal | None,
    total_borrowings: Decimal | None,
    assumptions: StressAssumptions,
    reported_interest_expense: Decimal | None,
    ebit: Decimal | None,
    available_liquidity: Decimal | None = None,
) -> StressResult:
    """Fallback when only the 10-K maturity table is available (no instrument terms).

    The current rate on maturing debt is ESTIMATED as an implied average rate:
        reported interest expense / total borrowings
    The fixed/floating mix is unknown, so floating-rate repricing is NOT
    modelled. Both limitations are attached to the result as warnings.
    Inputs are USD millions (as produced by metrics.inputs.CompanyInputs).
    """
    a, method = assumptions, StressMethod.SCHEDULE_LEVEL
    buckets = BUCKET_ORDER[: a.horizon_years]
    needed = {
        **{f"maturity_{b}": None if maturity_schedule is None else maturity_schedule.get(b)
           for b in buckets},
        "short_term_borrowings": short_term_borrowings,
        "total_borrowings": total_borrowings,
        "reported_interest_expense": reported_interest_expense,
    }
    missing = [k for k, v in needed.items() if v is None]
    if missing:
        return _insufficient(company_id, as_of_date, method, a,
                             f"missing input: {', '.join(missing)}")
    assert total_borrowings is not None and reported_interest_expense is not None
    assert short_term_borrowings is not None and maturity_schedule is not None
    if total_borrowings <= 0:
        return _insufficient(company_id, as_of_date, method, a,
                             "total borrowings are zero: no implied rate")

    maturing = short_term_borrowings + sum((maturity_schedule[b] or Decimal(0)) for b in buckets)
    if maturing > total_borrowings:
        return _insufficient(
            company_id, as_of_date, method, a,
            f"maturities in horizon ({maturing}) exceed total borrowings ({total_borrowings}): "
            "inputs are inconsistent (face vs carrying amount, or different dates)",
        )
    implied_rate = reported_interest_expense / total_borrowings * HUNDRED
    line = _stress_line("PORTFOLIO", "All borrowings (schedule-level)", "unknown",
                        total_borrowings, maturing, implied_rate, implied_rate, a)
    warnings = [
        f"current rate is an ESTIMATE: implied average rate {implied_rate:.2f}% = reported "
        "interest expense / total borrowings (period-end debt vs full-year interest)",
        "fixed/floating mix unknown: the benchmark shift is NOT applied to existing "
        "floating-rate debt, which understates stress if much debt is floating",
        "total borrowings are carrying amounts while maturities are face amounts",
    ]
    if a.rate_detail is not None:
        warnings.extend(a.rate_detail.warnings)
    warnings.append("annual run-rate: assumes all refinancing in the horizon has already happened")
    return _finish(company_id, as_of_date, method, a, (line,),
                   reported_interest_expense, ebit, available_liquidity, warnings)
