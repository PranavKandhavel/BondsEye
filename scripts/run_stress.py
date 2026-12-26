"""Run the refinancing stress test on the fictional sample airlines.

Run from the project root:  python scripts/run_stress.py

Benchmarks here are ILLUSTRATIVE hand-entered values (not FRED data), so the
script runs without an API key. Scenarios come from
config/refinancing_scenarios.toml. Everything printed is a scenario output,
not a reported fact.
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.ingestion.fred_observations import illustrative_observation
from debtwall.metrics.inputs import build_company_inputs
from debtwall.metrics.report import compute_company_metrics
from debtwall.metrics.result import MetricResult
from debtwall.models.debt import CreditFacility, DebtInstrument, DebtMaturityEntry
from debtwall.normalization.units import normalize_fact
from debtwall.rates.benchmarks import select_benchmark
from debtwall.rates.scenarios import indicative_refinancing_rate, load_scenario_set
from debtwall.stress_testing.engine import (
    StressResult,
    assumptions_from_scenario,
    stress_instruments,
    stress_schedule,
)
from debtwall.stress_testing.sensitivity import break_even_refinancing_rate, sensitivity_grid

SAMPLE = Path(__file__).parents[1] / "data" / "sample"
AS_OF = date(2025, 12, 31)
# ILLUSTRATIVE benchmark values for the fictional sample (not retrieved from FRED).
ILLUSTRATIVE_BENCHMARKS = {"DGS5": Decimal("3.80"), "SOFR": Decimal("4.30")}


def r2(value: Decimal | None) -> str:
    return "-" if value is None else f"{value.quantize(Decimal('0.01'), ROUND_HALF_UP):,}"


def cov(metric: MetricResult) -> str:
    return metric.status.replace("_", " ") if metric.value is None else f"{r2(metric.value)}x"


def print_result(r: StressResult) -> None:
    a = r.assumptions
    print(f"  -- {a.scenario_name}: new debt {r2(a.new_debt_rate_percent)}%, shift "
          f"{a.benchmark_shift_bps:+} bps, refinance share {a.refinance_share} [{r.method}]")
    if r.incremental_interest is None:
        print(f"     {r.status}: {r.explanation}")
        return
    print(f"     maturing {r2(r.maturing_total)} | refinanced {r2(r.refinanced_total)} | "
          f"repaid from liquidity {r2(r.repaid_from_liquidity_total)}")
    print(f"     incremental interest {r2(r.incremental_interest)} = refinancing "
          f"{r2(r.refinancing_effect)} + floating repricing {r2(r.floating_repricing_effect)} "
          f"+ repayment {r2(r.repayment_effect)}")
    print(f"     interest expense {r2(r.reported_interest_expense)} -> "
          f"{r2(r.stressed_interest_expense)} | coverage "
          f"{cov(r.metrics['interest_coverage'])} -> {cov(r.metrics['stressed_interest_coverage'])}"
          f" | EBIT - stressed interest {r2(r.metrics['ebit_minus_stressed_interest'].value)}"
          f" | liquidity after repayment {r2(r.metrics['liquidity_after_repayment'].value)}")


def main() -> None:
    scenario_set = load_scenario_set()
    selections = {
        sid: select_benchmark([illustrative_observation(sid, AS_OF, value)], sid, AS_OF)
        for sid, value in ILLUSTRATIVE_BENCHMARKS.items()
    }
    fixed = selections[scenario_set.fixed_rate_benchmark]
    floating = selections[scenario_set.floating_rate_benchmark]

    normalized = [normalize_fact(f) for f in load_facts_from_csv(SAMPLE / "fictional_airlines_fy2025.csv")]
    instruments = load_records_from_csv(SAMPLE / "debt_instruments_fy2025.csv", DebtInstrument)
    maturities = load_records_from_csv(SAMPLE / "debt_maturities_fy2025.csv", DebtMaturityEntry)
    facilities = load_records_from_csv(SAMPLE / "credit_facilities_fy2025.csv", CreditFacility)

    print(f"Benchmarks (ILLUSTRATIVE, not FRED): {fixed.series.series_id} {fixed.value_percent}%, "
          f"{floating.series.series_id} {floating.value_percent}% at {AS_OF}\n")

    for company_id in ("ALPHA", "BETA"):
        inputs = build_company_inputs(normalized, company_id, AS_OF, maturities, facilities)
        metrics = compute_company_metrics(inputs)
        liquidity = metrics["available_liquidity"].value
        borrowings = metrics["total_borrowings"].value
        print(f"== {company_id} (USD millions, annual run-rate) ==")
        base_result = None
        for scenario_name in scenario_set.scenarios:
            scenario = scenario_set.scenario_for(company_id, scenario_name)
            rate = indicative_refinancing_rate(fixed, scenario)
            a = assumptions_from_scenario(scenario, rate, floating)
            result = stress_instruments(company_id, AS_OF, instruments, a,
                                        inputs.interest_expense, inputs.operating_income,
                                        liquidity, inputs.short_term_borrowings)
            print_result(result)
            if scenario_name == "base":
                base_result = (a, result)

        assert base_result is not None
        a, result = base_result
        print("  -- schedule-level cross-check (base): uses only the maturity table")
        print_result(stress_schedule(company_id, AS_OF, inputs.maturity_schedule,
                                     inputs.short_term_borrowings, borrowings, a,
                                     inputs.interest_expense, inputs.operating_income, liquidity))

        be = break_even_refinancing_rate(result, Decimal("1.5"))
        print(f"  Break-even (base): {be.explanation}")

        spreads = [Decimal(s) for s in (300, 450, 600, 750, 900)]
        shifts = [Decimal(s) for s in (-50, 0, 100, 200)]
        grid = sensitivity_grid(
            lambda x: stress_instruments(company_id, AS_OF, instruments, x,
                                         inputs.interest_expense, inputs.operating_income),
            a, fixed.value_percent, shifts, spreads)
        use_ratio = all(p.stressed_interest_coverage is not None for p in grid)
        print("  " + ("Stressed interest coverage (x)" if use_ratio else
                      "EBIT - stressed interest (USD m; ratio not meaningful with an operating loss)")
              + ": rows = benchmark shift, columns = spread (bps)")
        print("  shift \\ spread " + "".join(f"{s:>9}" for s in spreads))
        for shift in shifts:
            row = [p for p in grid if p.benchmark_shift_bps == shift]
            values = [p.stressed_interest_coverage if use_ratio else p.ebit_minus_stressed_interest
                      for p in row]
            print(f"  {shift:>+14} " + "".join(f"{r2(v):>9}" for v in values))
        print("  Warnings (base):")
        for w in dict.fromkeys(result.warnings):
            print(f"   ! {w}")
        print()


if __name__ == "__main__":
    main()
