# Phase 6: Refinancing stress-testing engine

> Built in "speedrun" mode: read this to learn the phase on your own.
> Numbers are illustrative unless stated. Formulas are also in
> `docs/methodology.md` section 10.

## 1. The problem in one paragraph

Phase 3 measured interest coverage **today**. A lender wants to know what
happens **after** maturing debt is replaced at today's (often higher) rates,
and what happens if lenders only refinance part of it. Phase 6 answers that for
the **whole** debt portfolio. It shows how much interest changes, why it
changes, and whether earnings and liquidity can still carry it.

## 2. Concepts from first principles

### 2.1 Principal vs interest, once more

- **Principal** maturing is a one-off **cash** need (a balance sheet event).
  It's met by refinancing (new debt) or by paying from cash.
- **Interest** is a recurring **cost** (on the income statement). Refinancing
  changes it because the new debt has a new rate.

The stress test tracks both. Interest goes into coverage, and principal paid
from cash goes into liquidity.

### 2.2 Three reasons interest changes under a scenario

| Effect | What happens | Sign |
|---|---|---|
| **Refinancing** | Maturing debt is replaced at the new rate | + if the new rate > old rate |
| **Floating repricing** | Floating debt that does **not** mature resets with its benchmark (SOFR + margin) | + if rates rise |
| **Repayment** | Debt repaid from cash stops costing interest | always − (saves interest) |

**The mistake CLAUDE.md warns about:** applying the new rate only to the
maturing amount and forgetting the rest. The engine calculates **every**
instrument. Non-maturing fixed debt correctly shows zero change, and
non-maturing floating debt correctly reprices.

### 2.3 Cost vs availability

Lower interest cost isn't automatically good news. In the adverse scenario
BETA's interest *falls* (−6.85), because half the maturities are repaid from
cash instead of refinanced. But its liquidity goes to **−200**: it doesn't have
the cash. **A cost-only view would call the adverse case an improvement.** That's
why the engine reports `liquidity_after_repayment` alongside coverage.

### 2.4 Run-rate vs forecast

The result is an **annualized run-rate**: "once the refinancing is done, this
is the yearly interest bill". It isn't next year's income statement, because
debt maturing in November would only cost two months of new interest in that
year. Run-rate is the standard way to show the ongoing burden, and it is
slightly conservative.

## 3. Formulas, in words first

Per instrument, with horizon H (default 1 year):

- **Maturing** = principal due in years 1..H.
- **Refinanced** = maturing × refinance share. **Repaid** = the rest.
- **Remaining** = principal − maturing. It stays on its own terms.
- **Current interest** = principal × current rate.
- **Stressed interest** = remaining × (its rate after any benchmark shift)
  + refinanced × new debt rate.

```
incremental = refinanced × (new − current)                 refinancing effect
            + remaining × (stressed existing − current)    floating repricing effect
            − repaid × current                             repayment effect
```

Then:

```
stressed interest expense  = REPORTED interest expense + incremental interest
stressed interest coverage = EBIT / stressed interest expense   (n/m if EBIT ≤ 0)
EBIT − stressed interest   (USD m: meaningful even with losses)
liquidity after repayment  = available liquidity − repaid
```

## 4. Worked example (do it by hand, then check the test)

Portfolio (illustrative, `tests/unit/test_stress_engine.py`). SOFR 5%, shift
+100 bps, new debt rate 9%, 100% refinanced, horizon 1 year. Reported interest
200, EBIT 600.

| | F: 1,000 fixed 5%, due yr 1 | L: 500 at SOFR+3%, 100 due yr 1 | N: 2,000 fixed 4%, due yr 4 |
|---|---|---|---|
| Maturing | 1,000 | 100 | 0 |
| Remaining | 0 | 400 | 2,000 |
| Current rate | 5% | 5 + 3 = 8% | 4% |
| Stressed existing rate | 5% | 6 + 3 = 9% | 4% |
| Current interest | 50 | 40 | 80 |
| Stressed interest | 1,000 × 9% = 90 | 400 × 9% + 100 × 9% = 45 | 80 |
| Refinancing effect | 1,000 × 4% = 40 | 100 × 1% = 1 | 0 |
| Floating effect | 0 | 400 × 1% = 4 | 0 |

Incremental = 45. Stressed expense = 200 + 45 = 245. Coverage goes from
600 / 200 = **3.00×** to 600 / 245 = **2.45×**. EBIT − stressed interest = 355.

**Now with only 50% refinanced:** F: 500 × 9% = 45 vs 50 → −5. L: 400 × 9% +
50 × 9% = 40.5 vs 40 → +0.5. Total −4.5, and 550 must come from cash.

**Break-even** (what new rate pushes coverage to 2.0×?): the expense must be
600 / 2 = 300. The rate-independent part of the increment is
45 − 1,100 × 9% = −54. So r = 100 × (300 − 200 + 54) / 1,100 = **14.00%**.

## 5. Decision log: why it's built this way

| Decision | Alternatives rejected | Why |
|---|---|---|
| Stressed expense = **reported** expense + **change** | Replace reported with our coupon total | Reported interest includes fees, discount amortization, lease interest and capitalized interest that our instrument list lacks. Adding only the change keeps one consistent definition (gross interest expense, as in Phase 3) |
| Flag if coupons differ from reported by > 20% | Ignore, or force agreement | Mismatches are information (an incomplete list, or other items). Alpha 22% and Beta 31% are flagged in the sample |
| Whole-portfolio, per-instrument calculation | Apply the new rate to maturities only | Avoids the "forgot the floating debt" error. Each line is auditable |
| Split into 3 effects that must sum to the total | One net number | Explains *why* interest changed. The sum is tested as an invariant |
| `refinance_share` produces repaid principal and liquidity after repayment | Assume refinancing is always available | Distress is usually an availability problem. Shows BETA's −200 |
| Stressed coverage `not_meaningful` when EBIT ≤ 0, plus `ebit_minus_stressed_interest` | Report negative ratios | With losses the ratio rises as interest rises (−50/180 = −0.28×, −50/250 = −0.20×). That ranks scenarios backwards. The dollar shortfall always moves the right way. **Found while running the demo** |
| Schedule-level fallback using an implied rate | Refuse when there are no instrument terms | Real SEC data usually has only the maturity table. The fallback is useful but labelled as an estimate, with the floating-rate gap stated |
| Any floating instrument without SOFR → whole result `insufficient_data` | Skip that instrument | A partial total would understate stress. Project rule: no partial sums |
| Run-rate, EBIT held constant | Monthly timing model; EBIT stress | Transparent and explainable. It isolates the financing effect. The limits are documented |
| Engine takes plain `StressAssumptions`; `assumptions_from_scenario` bridges Phase 5 | Engine reads FRED or TOML itself | Pure, testable calculations. The UI (Phase 8) and backtest (Phase 9) can feed it any assumptions |
| Leases excluded | Include lease payments | Leases aren't refinanced in debt markets. CLAUDE.md requires keeping borrowings and leases separate |

## 6. Code walkthrough

1. `src/debtwall/stress_testing/engine.py`
   - `StressAssumptions`: every input assumption (validated).
   - `_stress_line`: the per-instrument formulas (about 20 lines, the core of the phase).
   - `stress_instruments`: picks each instrument's rate (fixed, or SOFR + margin),
     handles missing data, and checks reconciliation.
   - `stress_schedule`: the fallback (one "portfolio" line at the implied rate).
   - `_finish`: totals, coverage, shortfall, liquidity after repayment.
2. `src/debtwall/stress_testing/sensitivity.py`: `sensitivity_grid` and
   `break_even_refinancing_rate`.
3. `scripts/run_stress.py`: runs everything on the fictional sample.
4. `tests/unit/test_stress_engine.py`: every number in section 4.

## 7. What the sample shows (illustrative benchmarks: DGS5 3.80%, SOFR 4.30%)

```powershell
python scripts/run_stress.py
```

| | Alpha (profitable) | Beta (operating loss) |
|---|---|---|
| Base: incremental interest | +27.75 | +2.95 |
| Base: coverage | 3.00× → 2.75× | n/m (EBIT −50) |
| Base: EBIT − stressed interest | 572 | −233 |
| Adverse: liquidity after repayment | 2,400 | **−200** |
| Break-even rate for 1.5× | 42% | none (EBIT ≤ 0) |
| Instrument vs schedule method (base increment) | 27.75 vs 34.40 | 2.95 vs 32.42 |

Read it like this. Alpha's problem isn't refinancing cost: coverage barely
moves, even in the worst cell of the grid (2.23×). Beta's problem is
**earnings and liquidity**, not rates. It doesn't cover interest even before
stress, and it can't repay what lenders won't refinance. The schedule method
gives a bigger increment because it assumes the maturing debt costs the
average rate, whereas Beta's maturing debt is an 8% bond.

## 8. Pitfalls the code guards against

| Pitfall | Test |
|---|---|
| Refinancing the whole instrument instead of the maturing part | `test_only_maturing_amount_is_refinanced` |
| Forgetting floating debt that doesn't mature | `test_floating_debt_reprices_even_without_refinancing` |
| Effects not adding up | `test_effects_add_up_to_incremental_interest` |
| Negative-EBIT ratio ranking backwards | `test_negative_ebit_makes_stressed_ratio_not_meaningful`, `test_shortfall_worsens_as_rates_rise_even_with_losses` |
| Missing instruments read as "no debt" | `test_missing_instruments_is_insufficient_not_zero` |
| Floating debt with no benchmark silently skipped | `test_floating_debt_without_benchmark_is_insufficient` |
| Thousands mixed with millions | `test_thousands_are_converted_to_millions` |
| Inconsistent schedule inputs | `test_schedule_level_inconsistent_inputs_are_insufficient` |

## 9. Things to check yourself

1. Recompute the Alpha base increment by hand from
   `data/sample/debt_instruments_fy2025.csv`. (Hint: only A1 and A2 have
   year-1 repayments. The answer is 27.75.)
2. Read `docs/assumptions_and_limitations.md` section E. Decide whether
   Phase 3's baseline interest coverage should also become "not meaningful"
   for EBIT ≤ 0 before Phase 7 uses it in risk rules.
3. Should liquidity after repayment keep a minimum operating cash buffer?
   Your answer becomes a Phase 7 assumption.

## 10. Interview questions

1. **Walk me through your refinancing stress test.**
   Take the debt maturing in the next 12 months. Assume a share of it is
   refinanced at benchmark + spread, and the rest is repaid from liquidity.
   Recalculate interest on every instrument, including floating debt
   repricing. Add the change to reported interest expense, then recompute
   coverage and liquidity.
2. **Why add the change to reported interest instead of recalculating it?**
   Reported interest includes items I can't see instrument by instrument. Using
   the change keeps the definition consistent and avoids mixing a coupon
   calculation with an accounting figure. I flag large gaps between the two.
3. **Interest fell in your adverse scenario. Is that good?**
   No. It fell because debt was repaid from cash, since lenders only
   refinanced half. Liquidity went negative, so the real risk moved from cost
   to availability. That's why I show both.
4. **Why is coverage "not meaningful" for a loss-making company?**
   With negative EBIT the ratio gets closer to zero as interest rises, so it
   would rank a worse scenario as better. I report EBIT minus stressed
   interest instead, which always worsens as interest rises.
5. **What assumptions could change your conclusion?**
   The spread and the refinance share (by far the biggest), the benchmark
   tenor, holding EBIT constant, ignoring hedges and leases, and the implied
   rate in the fallback method. The sensitivity grid and break-even rate show
   how much each one matters.

## 11. Gate question (answer without notes)

*Take one scenario and explain every step: what matures, what is refinanced,
what each instrument's rate becomes, how the three effects add up, how
coverage and liquidity change. Then name the two assumptions most likely to
change the conclusion, and say why.*
