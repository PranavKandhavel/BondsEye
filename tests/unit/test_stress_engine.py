"""Refinancing stress-test engine tests, with hand-calculated expected values.

Test portfolio (USD millions, as of 2025-12-31), SOFR 5.00%:
  F  1,000 fixed 5.00%, bullet in year 1
  L    500 floating SOFR + 3.00% (= 8.00%), 100 due year 1, 400 due year 3
  N  2,000 fixed 4.00%, bullet in year 4
Reported interest expense 200, EBIT 600.
"""

from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.metrics.result import MetricStatus
from debtwall.models.debt import DebtInstrument, MaturityBucket
from debtwall.normalization.units import normalize_fact
from debtwall.stress_testing.engine import (
    StressAssumptions,
    stress_instruments,
    stress_schedule,
)
from debtwall.stress_testing.sensitivity import break_even_refinancing_rate, sensitivity_grid

AS_OF = date(2025, 12, 31)
D = Decimal
SAMPLE = Path(__file__).parents[2] / "data" / "sample"


def inst(instrument_id: str, principal: int, schedule: list[int], maturity: date,
         **overrides: Any) -> DebtInstrument:
    fields: dict[str, Any] = {
        "company_id": "T", "as_of_date": AS_OF, "scale": "millions", "currency": "USD",
        "filing_date": date(2026, 2, 1), "source": "test", "instrument_id": instrument_id,
        "name": instrument_id, "instrument_type": "bond", "security": "unsecured",
        "rate_type": "fixed", "fixed_rate_percent": D(5), "repayment_type": "bullet",
        "maturity_date": maturity, "principal_outstanding": D(principal),
        **{f"repayment_{k}": D(v) for k, v in zip(
            ["year_1", "year_2", "year_3", "year_4", "year_5", "thereafter"], schedule)},
    }
    fields.update(overrides)
    return DebtInstrument(**fields)


PORTFOLIO = [
    inst("F", 1000, [1000, 0, 0, 0, 0, 0], date(2026, 6, 30)),
    inst("L", 500, [100, 0, 400, 0, 0, 0], date(2028, 6, 30), instrument_type="term_loan",
         rate_type="floating", fixed_rate_percent=None, benchmark="SOFR",
         margin_percent=D(3), repayment_type="amortizing"),
    inst("N", 2000, [0, 0, 0, 2000, 0, 0], date(2029, 6, 30), fixed_rate_percent=D(4)),
]


def assume(rate: str = "9", shift: int = 100, share: str = "1", horizon: int = 1,
           sofr: str | None = "5") -> StressAssumptions:
    return StressAssumptions("test", D(rate), D(shift), D(share), horizon,
                             None if sofr is None else D(sofr))


def run(a: StressAssumptions, instruments: list[DebtInstrument] | None = PORTFOLIO,
        interest: Decimal | None = D(200), ebit: Decimal | None = D(600),
        liquidity: Decimal | None = None):
    return stress_instruments("T", AS_OF, instruments, a, interest, ebit, liquidity)


def test_full_refinancing_hand_calculation() -> None:
    r = run(assume())
    lines = {line.instrument_id: line for line in r.lines}
    # F: 1,000 x 5% = 50 now; refinanced at 9% -> 90. Increment 40.
    assert lines["F"].current_interest == D(50)
    assert lines["F"].stressed_interest == D(90)
    # L: 500 x 8% = 40 now. Stressed: 400 remaining x 9% (SOFR +1%) = 36,
    #    plus 100 refinanced x 9% = 9 -> 45. Increment 5 = refi 1 + floating 4.
    assert lines["L"].stressed_interest == D(45)
    assert lines["L"].refinancing_effect == D(1)
    assert lines["L"].floating_repricing_effect == D(4)
    # N: nothing matures, fixed rate: no change.
    assert lines["N"].incremental_interest == 0
    # Totals: current 170, stressed 215, increment 45.
    assert (r.current_interest_run_rate, r.stressed_interest_run_rate) == (D(170), D(215))
    assert r.incremental_interest == D(45)
    assert r.maturing_total == D(1100) and r.refinanced_total == D(1100)
    # Stressed expense = reported 200 + 45 = 245. Coverage 600/245 = 2.4490 (was 3.0).
    assert r.stressed_interest_expense == D(245)
    assert r.metrics["interest_coverage"].value == D(3)
    assert r.metrics["stressed_interest_coverage"].value == D(600) / D(245)


def test_effects_add_up_to_incremental_interest() -> None:
    for share in ("0", "0.5", "1"):
        r = run(assume(share=share))
        assert r.refinancing_effect + r.floating_repricing_effect + r.repayment_effect == \
            r.incremental_interest


def test_partial_refinancing_and_liquidity() -> None:
    r = run(assume(share="0.5"), liquidity=D(400))
    # F: 500 refinanced at 9% = 45 vs 50 now; 500 repaid saves 25. Increment -5.
    # L: 400 x 9% + 50 x 9% = 40.5 vs 40. Increment +0.5. Total -4.5.
    assert r.incremental_interest == D("-4.5")
    # Principal repaid from liquidity: 500 + 50 = 550; 400 - 550 = -150.
    assert r.repaid_from_liquidity_total == D(550)
    after = r.metrics["liquidity_after_repayment"]
    assert after.value == D(-150)
    assert after.warnings  # cannot be covered


def test_floating_debt_reprices_even_without_refinancing() -> None:
    r = run(assume(share="0", shift=100))
    lines = {line.instrument_id: line for line in r.lines}
    # L: 400 remaining x +1% = +4; 100 repaid saves 100 x 8% = 8.
    assert lines["L"].floating_repricing_effect == D(4)
    assert lines["L"].repayment_effect == D(-8)


def test_only_maturing_amount_is_refinanced() -> None:
    lines = {line.instrument_id: line for line in run(assume()).lines}
    assert lines["L"].refinanced == D(100)   # not the whole 500
    assert lines["N"].refinanced == 0         # year-4 bullet is outside a 1-year horizon


def test_longer_horizon_includes_later_buckets() -> None:
    r = run(assume(horizon=3))
    assert r.maturing_total == D(1500)  # F 1,000 + L 100 + L 400 (year 3)


def test_scenario_rate_change_moves_result() -> None:
    low, high = run(assume(rate="7")), run(assume(rate="11"))
    # 1,100 refinanced x 4 percentage points = 44 more interest.
    assert high.incremental_interest - low.incremental_interest == D(44)


def test_missing_instruments_is_insufficient_not_zero() -> None:
    r = run(assume(), instruments=None)
    assert r.status == MetricStatus.INSUFFICIENT_DATA
    assert r.incremental_interest is None and not r.metrics


def test_floating_debt_without_benchmark_is_insufficient() -> None:
    r = run(assume(sofr=None))
    assert r.status == MetricStatus.INSUFFICIENT_DATA
    assert "floating" in r.explanation


def test_no_debt_means_no_incremental_interest() -> None:
    r = run(assume(), instruments=[], interest=D(0))
    assert r.incremental_interest == 0
    assert r.metrics["stressed_interest_coverage"].status == MetricStatus.NOT_MEANINGFUL


def test_missing_interest_expense_blocks_coverage_only() -> None:
    r = run(assume(), interest=None)
    assert r.incremental_interest == D(45)
    assert r.metrics["stressed_interest_coverage"].status == MetricStatus.INSUFFICIENT_DATA


def test_negative_ebit_makes_stressed_ratio_not_meaningful() -> None:
    # -100/200 = -0.50x before stress, -100/245 = -0.41x after: the ratio
    # "improves" as interest rises, so it is not shown. The shortfall is.
    r = run(assume(), ebit=D(-100))
    assert r.metrics["stressed_interest_coverage"].status == MetricStatus.NOT_MEANINGFUL
    shortfall = r.metrics["ebit_minus_stressed_interest"]
    assert shortfall.value == D(-345) and shortfall.warnings  # -100 - 245
    assert break_even_refinancing_rate(r, D(1)).rate_percent is None


def test_shortfall_worsens_as_rates_rise_even_with_losses() -> None:
    low = run(assume(rate="7"), ebit=D(-100)).metrics["ebit_minus_stressed_interest"].value
    high = run(assume(rate="11"), ebit=D(-100)).metrics["ebit_minus_stressed_interest"].value
    assert high < low


def test_positive_ebit_shortfall_hand_calculation() -> None:
    # 600 - 245 = 355 of earnings left after stressed interest.
    assert run(assume()).metrics["ebit_minus_stressed_interest"].value == D(355)


def test_other_companies_records_are_ignored() -> None:
    other = inst("Z", 999, [999, 0, 0, 0, 0, 0], date(2026, 6, 30), company_id="OTHER")
    assert run(assume(), instruments=PORTFOLIO + [other]).maturing_total == D(1100)


def test_reconciliation_warning_when_instruments_miss_interest() -> None:
    # Instrument interest 170 vs reported 300: 43% gap -> flagged.
    r = run(assume(), interest=D(300))
    assert any("differs from reported interest" in w for w in r.warnings)
    assert not any("differs" in w for w in run(assume()).warnings)  # 170 vs 200 = 15%


def test_thousands_are_converted_to_millions() -> None:
    bond = inst("K", 1_000_000, [1_000_000, 0, 0, 0, 0, 0], date(2026, 6, 30), scale="thousands")
    r = run(assume(shift=0), instruments=[bond], interest=D(50))
    assert r.principal_total == D(1000)
    assert r.incremental_interest == D(40)  # 1,000 x (9% - 5%)


# --- break-even and sensitivity ----------------------------------------------

def test_break_even_rate_hand_calculation() -> None:
    # Target 2.0x -> stressed expense must be 600 / 2 = 300.
    # Other (rate-independent) increment = 45 - 1,100 x 9% = -54.
    # r = 100 x (300 - 200 + 54) / 1,100 = 14.00%
    be = break_even_refinancing_rate(run(assume()), D(2))
    assert be.rate_percent == D(14)
    check = run(assume(rate="14"))
    assert check.metrics["stressed_interest_coverage"].value == D(2)


def test_break_even_when_already_below_target() -> None:
    # EBIT 200 -> expense must be 100: r = 100 x (100 - 200 + 54) / 1,100 < 0.
    # (With EBIT 300 the answer is a positive 0.36%, so that is not this case.)
    be = break_even_refinancing_rate(run(assume(), ebit=D(200)), D(2))
    assert be.rate_percent is None and "0%" in be.explanation


def test_sensitivity_grid_shape_and_direction() -> None:
    points = sensitivity_grid(lambda a: run(a), assume(), D("3.5"),
                              [D(0), D(100)], [D(300), D(500), D(700)])
    assert len(points) == 6
    # First point: 3.5% + 0 + 3.0% = 6.5%.
    assert points[0].new_debt_rate_percent == D("6.5")
    same_shift = [p.stressed_interest_coverage for p in points[:3]]
    assert same_shift == sorted(same_shift, reverse=True)  # wider spread -> lower coverage


def test_sensitivity_grid_with_operating_loss_uses_shortfall() -> None:
    points = sensitivity_grid(lambda a: run(a, ebit=D(-100)), assume(), D("3.5"),
                              [D(0)], [D(300), D(700)])
    assert all(p.coverage_status == MetricStatus.NOT_MEANINGFUL for p in points)
    assert points[1].ebit_minus_stressed_interest < points[0].ebit_minus_stressed_interest


# --- schedule-level fallback ---------------------------------------------------

def schedule(**values: int | None) -> dict[MaturityBucket, Decimal | None]:
    base: dict[str, int | None] = {"year_1": 800, "year_2": 500, "year_3": 400,
                                   "year_4": 300, "year_5": 200, "thereafter": 1000}
    base.update(values)
    return {MaturityBucket(k): None if v is None else D(v) for k, v in base.items()}


def test_schedule_level_hand_calculation() -> None:
    # Implied rate 200 / 4,000 = 5%. Maturing 800 + short-term 100 = 900.
    # Increment = 900 x (9% - 5%) = 36. Coverage 500 / 236 = 2.1186x.
    r = stress_schedule("T", AS_OF, schedule(), D(100), D(4000), assume(), D(200), D(500))
    assert r.maturing_total == D(900)
    assert r.incremental_interest == D(36)
    assert r.metrics["stressed_interest_coverage"].value == D(500) / D(236)
    assert any("ESTIMATE" in w for w in r.warnings)
    assert any("floating" in w for w in r.warnings)


def test_schedule_level_missing_bucket_is_insufficient() -> None:
    r = stress_schedule("T", AS_OF, schedule(year_1=None), D(100), D(4000), assume(), D(200), D(500))
    assert r.status == MetricStatus.INSUFFICIENT_DATA and "maturity_year_1" in r.explanation


def test_schedule_level_inconsistent_inputs_are_insufficient() -> None:
    r = stress_schedule("T", AS_OF, schedule(), D(100), D(500), assume(), D(200), D(500))
    assert r.status == MetricStatus.INSUFFICIENT_DATA and "exceed" in r.explanation


# --- sample data (fictional Alpha Air) -----------------------------------------

def test_alpha_sample_base_case() -> None:
    instruments = load_records_from_csv(SAMPLE / "debt_instruments_fy2025.csv", DebtInstrument)
    facts = [normalize_fact(f) for f in load_facts_from_csv(SAMPLE / "fictional_airlines_fy2025.csv")]
    value = {nf.fact.metric: nf.value_usd_millions for nf in facts if nf.fact.company_id == "ALPHA"}
    # Illustrative: SOFR 4.30%, new debt 8.30%, no shift.
    r = stress_instruments("ALPHA", AS_OF, instruments, assume(rate="8.30", shift=0, sofr="4.30"),
                           value["interest_expense"], value["operating_income"])
    # A1: 300 maturing x (8.30% - 6.55%) = 5.25. A2: 500 x (8.30% - 3.80%) = 22.50.
    assert r.incremental_interest == D("27.75")
    # Coverage: 900 / (300 + 27.75) = 2.746x, from 3.00x.
    assert r.metrics["stressed_interest_coverage"].value == D(900) / D("327.75")
    # Instrument interest 367 vs reported 300: flagged for review.
    assert any("differs from reported interest" in w for w in r.warnings)
