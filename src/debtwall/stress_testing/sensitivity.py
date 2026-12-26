"""Sensitivity analysis: how results move as the assumptions move.

A single scenario hides how fragile its answer is. A grid of benchmark
shifts x credit spreads shows which assumption the conclusion depends on,
and the break-even rate turns the question around: "how high can the
refinancing rate go before coverage falls to the target?"
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal

from debtwall.metrics.result import MetricStatus
from debtwall.rates.scenarios import bps_to_percent
from debtwall.stress_testing.engine import HUNDRED, StressAssumptions, StressResult


@dataclass(frozen=True)
class SensitivityPoint:
    benchmark_shift_bps: Decimal
    spread_bps: Decimal
    new_debt_rate_percent: Decimal
    incremental_interest: Decimal | None
    stressed_interest_coverage: Decimal | None
    coverage_status: MetricStatus
    # Meaningful even with an operating loss (unlike the ratio).
    ebit_minus_stressed_interest: Decimal | None


def sensitivity_grid(
    run: Callable[[StressAssumptions], StressResult],
    base: StressAssumptions,
    observed_fixed_benchmark_percent: Decimal,
    shifts_bps: Sequence[Decimal],
    spreads_bps: Sequence[Decimal],
) -> list[SensitivityPoint]:
    """Re-run the stress test for every (shift, spread) pair.

    `run` is the stress function with the company's data already bound, e.g.
    lambda a: stress_instruments(cid, as_of, instruments, a, interest, ebit).
    The new debt rate is rebuilt each time as benchmark + shift + spread.
    """
    points: list[SensitivityPoint] = []
    for shift in shifts_bps:
        for spread in spreads_bps:
            rate = observed_fixed_benchmark_percent + bps_to_percent(shift) + bps_to_percent(spread)
            if rate < 0:
                raise ValueError(f"shift {shift} and spread {spread} give a negative rate")
            assumptions = replace(
                base,
                scenario_name=f"{base.scenario_name} [shift {shift:+} bps, spread {spread} bps]",
                new_debt_rate_percent=rate,
                benchmark_shift_bps=shift,
                rate_detail=None,
            )
            result = run(assumptions)
            coverage = result.metrics.get("stressed_interest_coverage")
            shortfall = result.metrics.get("ebit_minus_stressed_interest")
            points.append(SensitivityPoint(
                benchmark_shift_bps=shift,
                spread_bps=spread,
                new_debt_rate_percent=rate,
                incremental_interest=result.incremental_interest,
                stressed_interest_coverage=None if coverage is None else coverage.value,
                coverage_status=(MetricStatus.INSUFFICIENT_DATA if coverage is None
                                 else coverage.status),
                ebit_minus_stressed_interest=None if shortfall is None else shortfall.value,
            ))
    return points


@dataclass(frozen=True)
class BreakEven:
    target_coverage: Decimal
    # The new-debt rate (percent) at which stressed coverage equals the target.
    rate_percent: Decimal | None
    explanation: str


def break_even_refinancing_rate(result: StressResult, target_coverage: Decimal) -> BreakEven:
    """Solve EBIT / stressed interest expense = target for the new debt rate r.

    Stressed interest expense is linear in r:
        reported + (everything not depending on r) + refinanced_total x r / 100
    so  r = 100 x (EBIT / target - reported - other) / refinanced_total.
    Other assumptions (shift on floating debt, refinance share) stay as in `result`.
    """
    if target_coverage <= 0:
        raise ValueError("target_coverage must be positive")
    if result.status != MetricStatus.CALCULATED:
        return BreakEven(target_coverage, None, "stress result not calculated")
    ebit, reported = result.ebit, result.reported_interest_expense
    refinanced = result.refinanced_total
    if ebit is None or reported is None or refinanced is None or result.incremental_interest is None:
        return BreakEven(target_coverage, None, "missing EBIT or interest expense")
    if ebit <= 0:
        return BreakEven(target_coverage, None,
                         "EBIT is not positive: coverage is below any positive target at every rate")
    if refinanced == 0:
        return BreakEven(target_coverage, None,
                         "nothing is refinanced: coverage does not depend on the new debt rate")

    rate_now = result.assumptions.new_debt_rate_percent
    other = result.incremental_interest - refinanced * rate_now / HUNDRED
    rate = HUNDRED * (ebit / target_coverage - reported - other) / refinanced
    if rate < 0:
        return BreakEven(target_coverage, None,
                         f"coverage is below {target_coverage}x even at a 0% refinancing rate")
    return BreakEven(target_coverage, rate,
                     f"coverage reaches {target_coverage}x at a new debt rate of {rate:.2f}%")
