# Assumptions and limitations

Each item states what is assumed, where it's set, and what it can get wrong.
This covers what's implemented up to **Phase 6**. Earlier-phase limitations are
also covered in `docs/methodology.md` and the learning notes.

## A. Scenario assumptions (all editable in `config/refinancing_scenarios.toml`)

| Assumption | Default | Why this default | What it can get wrong |
|---|---|---|---|
| New debt tenor and type | 5-year fixed-rate notes, benchmark `DGS5` | A common tenor for airline bonds and secured notes | The company may borrow shorter or longer, or floating, or secured at a lower rate |
| Floating benchmark | `SOFR` | Most US floating-rate loans now reference SOFR | Loans usually use Term SOFR (1 or 3 months), which differs slightly from overnight SOFR. Some may have rate floors or hedges |
| Benchmark shift | −50 / 0 / +100 bps | Illustrative "rates ease / unchanged / rise" | Real rate moves aren't parallel across tenors |
| Credit spread | 300 / 450 / 750 bps | Illustrative points across a broad high-yield range | **Not calibrated to any company.** A strong airline may borrow far tighter, a distressed one far wider, or not at all |
| Refinance share | 100% / 100% / 50% | The adverse case tests partial market access | Real access is binary in a crisis, conditional on collateral, and can also include equity or asset sales |
| Benchmark staleness | 7 days | Covers weekends and holidays | A volatile week can still move rates a lot |

**These defaults were set without looking at any company's outcome,
including Spirit's November 2024 bankruptcy. They must not be tuned to it.**
If they ever are, that has to be disclosed alongside the backtest (CLAUDE.md section 7).

## B. Structural simplifications in the stress engine

1. **One refinancing rate for all maturing debt.** Actual terms vary by
   seniority, collateral, currency, tenor, fees and market access.
2. **Annual run-rate, not a forecast.** It assumes all refinancing in the
   horizon has already happened, at today's EBIT. Mid-year timing, fees and
   original-issue discounts are ignored.
3. **EBIT is held constant.** In a real stress, earnings usually fall at the
   same time as funding costs rise. The engine isolates the financing effect only.
4. **Parallel benchmark shift.** The same move is applied to the fixed-rate
   benchmark and to SOFR.
5. **Interest rate hedges, rate floors and caps are ignored.**
6. **Leases are excluded.** Lease payments aren't refinanced through debt
   markets in this model. Aircraft lease renewals carry their own repricing risk.
7. **Short-term borrowings** are stressed only in the schedule-level method,
   or if entered as an instrument.
8. **Repayment from liquidity is a simple subtraction.** It doesn't model the
   minimum cash an airline needs to operate, or covenant minimum-liquidity
   requirements.

## C. Schedule-level fallback (when instrument terms are unavailable)

- The current rate is **estimated**: reported interest expense ÷ period-end
  total borrowings. This mixes a full-year flow with a year-end balance. It can
  include finance-lease interest and fees, and is distorted if debt changed a
  lot during the year.
- The fixed/floating mix is unknown, so floating-rate repricing isn't
  modelled. That **understates** stress for floating-heavy borrowers.
- Carrying amounts (balance sheet) are compared with face amounts (maturity table).

## D. Data and source limitations

- **Benchmark ≠ borrowing rate.** A Treasury yield or SOFR is only the
  risk-free component.
- **FRED vintages:** a value fetched today may include revisions made after
  the as-of date. Treasury yields are rarely revised, but strict backtests
  should fetch with `--vintage`.
- **ICE BofA spread indices** on FRED are references, not benchmarks. FRED
  restricts how much of their history it shows. They are index averages, not
  company spreads.
- **Sample-data benchmarks are illustrative** (hand-entered DGS5 3.80% and
  SOFR 4.30%), and results that use them carry an "ILLUSTRATIVE" warning.
- **Fictional sample instruments don't reconcile to reported interest.**
  Instrument coupons are 22% above (Alpha) and 31% above (Beta) the reported
  interest expense, and the engine flags this. That's a useful demonstration,
  not a target to fix.

## E. Open questions for review

1. The Phase 3 baseline `interest_coverage` reports negative values when EBIT
   < 0. That's fine for one company in one period, but it can rank companies
   backwards when their interest expense differs. Phase 6 treats *stressed*
   coverage with EBIT ≤ 0 as not meaningful. Should the baseline do the same
   before the Phase 7 risk rules use it?
2. Should a minimum operating cash balance be subtracted in
   `liquidity_after_repayment`? Airlines hold large cash balances for
   operations and card-processor holdbacks.
