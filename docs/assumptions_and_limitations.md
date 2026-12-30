# Assumptions and limitations

Each item states what is assumed, where it's set, and what it can get wrong.
This covers what's implemented up to **Phase 10**. Earlier-phase limitations are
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

## E. Screening thresholds (Phase 7, `config/risk_thresholds.toml`)

| Threshold | Default | What it can get wrong |
|---|---|---|
| Liquidity coverage Watch / At risk | 1.5× / 1.0× | It ignores the minimum operating cash an airline needs. Undrawn facilities may have conditions (covenants, borrowing bases) |
| Stressed coverage Watch / At risk | 2.5× / 1.5× | It holds EBIT constant. One year's EBIT may be unusually good or bad |
| Borrowings / EBITDA Watch / At risk | 4.0× / 6.0× | Leases are excluded, so lease-heavy airlines look less levered than they are |
| Peak-year share Watch | 30% | Shares ignore size. The cap means concentration can only add a Watch |
| Funding gap At risk | < 0 after a 0 buffer | **Buffer default is 0** (an open analyst choice). A real minimum cash level would make this stricter |
| Large refinancing need | 500 USD m | An absolute size: a large airline almost always qualifies |

- These are **analyst choices informed by general credit practice, not
  standards**. Different banks use different levels.
- They were **not calibrated to the Spirit outcome**. If they are changed
  after seeing the backtest, the change has to be disclosed (Phase 9).
- **False positives and negatives:** fixed thresholds flag a company at 0.99×
  and not one at 1.01×. Always read the drivers and values, not only the label.
- **Qualitative factors are absent:** management, fleet, labour, competition,
  regulatory actions (e.g. a blocked merger), operational disruption, and the
  willingness of lenders and lessors to support the company.

## F. Decisions taken for earlier open questions (speedrun defaults, review them)

1. *Negative EBIT and interest coverage.* The Phase 3 metric is unchanged.
   The risk rule treats EBIT ≤ 0 as At risk directly and never uses the
   negative ratio. The baseline ratio is still *displayed* with its warning.
2. *Minimum cash buffer.* It's configurable as
   `minimum_cash_buffer_usd_millions`, and is **0 by default**. Choosing a value
   (e.g. a share of annual revenue) is an analyst decision still to be made.

## G. Dashboard and report limitations (Phase 8)

- Only the fictional sample dataset is wired in. Real SEC data (Phase 4 output)
  and FRED benchmarks (Phase 5) aren't yet connected to the dashboard.
- Benchmarks in the dashboard are illustrative inputs typed in by the user.
- Sample reports in `docs/sample_reports/` describe fictional companies.

## H. Backtest limitations (Phase 9)

- **Run on real data, not yet human-verified.** The 2026-12-30 run uses
  unverified inputs; see the status and open items in `docs/backtest_findings.md`.
- **Stale information by design.** Annual figures only: at a 31 Dec 2023
  cutoff the model sees FY2022 figures, which are 12 months old. Deterioration
  visible in the 2023 10-Qs is missed until LTM figures are implemented.
- **One case is not a validation.** There's no base rate of false positives.
  Thresholds weren't tuned to the outcome, but the project was designed
  knowing that Spirit later failed. That knowledge could have shaped which
  measures were chosen (a subtle form of hindsight). Disclose it.
- **Manual extraction risk.** Debt maturity tables and facilities are typed in
  by a person. Each must be verified against the filing and logged.
- **Ticker and identity.** Spirit's ticker may have changed after its
  restructuring, so everything is keyed on CIK, which must be verified first.
- **Market data vintages.** Treasury yields are rarely revised, but the
  backtest still fetches the vintage as of the cutoff.
