# Methodology

This document describes the calculations **implemented** as of Phase 10. Code:
`src/debtwall/metrics/` (calculations), `src/debtwall/ingestion/` (source
data selection, section 8), `src/debtwall/rates/` (benchmarks and scenario
rates, section 9), `src/debtwall/stress_testing/` (section 10),
`src/debtwall/risk/` (screening labels, section 11) and
`src/debtwall/analysis.py` (orchestration for the dashboard and reports,
section 12) and `src/debtwall/backtest/` (section 13). Every assumption is also listed in
`docs/assumptions_and_limitations.md`.

## 1. General rules

| Rule | Detail |
|---|---|
| Units | All inputs and money outputs are **USD millions**, converted from the reported scale (Phase 1). Ratios are in **×**. Shares are in **%** (10.5 means 10.5%) |
| Precision | Calculations use Python `Decimal` at full precision. Rounding happens **only for display**, half up (1.625 → 1.63) |
| Period | One fiscal year. Balance-sheet inputs are taken at the fiscal year end (`as_of_date`). Income and cash flow inputs are for the year ending on that date |
| Result shape | Every metric returns a `MetricResult`: value, status, unit, formula, inputs used, explanation and warnings |
| Missing data | Any missing required input → `insufficient_data`. Never treated as zero. Never a partial sum |
| Undefined ratios | Zero denominator, or a negative denominator that would rank companies backwards → `not_meaningful`, with the reason |
| Sign convention | Costs and balances (interest expense, capex, cash, debt, maturities) must be ≥ 0. A negative value raises an error, because it's a data defect, not a financial condition |
| No labels in metrics | Metrics measure. They don't classify. Thresholds live only in the risk layer (section 11) |

### Status values

| Status | Meaning | Example |
|---|---|---|
| `calculated` | A value was produced (it may carry warnings) | Beta interest coverage −0.28×, with an "operating loss" warning |
| `not_meaningful` | Inputs exist, but no sensible number exists | Debt / EBITDA when EBITDA ≤ 0 |
| `insufficient_data` | A required input is missing | Beta free cash flow (capex missing) |

### Analyst configuration (`MetricsConfig`)

| Setting | Default | Effect |
|---|---|---|
| `horizon_years` | 1 | The maturity horizon: buckets years 1..N (1–5 allowed). Always stated with results |
| `include_facilities_expiring_within_horizon` | `False` | Whether a credit facility that expires on or before the horizon end counts toward liquidity |

## 2. Liquidity

### Eligible cash
- **In words:** cash the company can freely use.
- **Formula:** `eligible cash = cash and cash equivalents`. Restricted cash is excluded.
- **Example:** Alpha 1,300 (restricted 200 excluded). Beta 400.
- **Limitation:** some unrestricted cash is needed for daily operations, so this is an upper bound.

### Committed facility headroom
- **Formula:** `Σ (commitment − drawn − letters of credit)` over committed facilities, excluding those expiring on or before the horizon end (unless configured otherwise).
- **Example:** Alpha 1,500 − 0 − 0 = **1,500**. Beta 300 − 100 − 150 = 50, but the facility expires 2026-11-30, inside the 12-month horizon, so it's excluded → **0**.
- **Missing data:** facilities not collected → `insufficient_data`. Collected but the company has none → 0.
- **Limitation:** a covenant breach can block drawing even on a committed line.

### Available liquidity
- **Formula:** `eligible cash + committed facility headroom`
- **Example:** Alpha 1,300 + 1,500 = **2,800**. Beta 400 + 0 = **400**.

### Maturities within horizon
- **Formula:** `Σ long-term debt maturities in years 1..N + short-term borrowings`
- **Example (12 months):** Alpha 800 + 0 = **800**. Beta 1,200 + 100 = **1,300**.
- **Limitations:**
  - It adds face amounts (the maturity table) to the carrying amount of short-term borrowings.
  - It excludes interest and lease payments.
  - Only whole annual buckets are used.

### Cash coverage and liquidity coverage of near-term maturities
- **In words:** how many times usable cash (or cash plus committed credit lines) covers borrowings due within the horizon.
- **Formulas:** `cash coverage = eligible cash ÷ maturities within horizon`; `liquidity coverage = available liquidity ÷ maturities within horizon`
- **Units:** ×. Below 1.0× means current resources don't cover what's due, so refinancing, cash generation or asset sales are needed.
- **Example:**

  | | Alpha | Beta |
  |---|---|---|
  | Cash coverage | 1,300 ÷ 800 = 1.63× | 400 ÷ 1,300 = 0.31× |
  | Liquidity coverage | 2,800 ÷ 800 = 3.50× | 400 ÷ 1,300 = 0.31× |

- **Edge cases:** nothing due → `not_meaningful`. Coverage below 1 → warning.
- **Limitation:** a static snapshot. It ignores cash generated or burned during the horizon.

### Current ratio
- **Formula:** `total current assets ÷ total current liabilities`
- **Example:** Alpha 2,500 ÷ 4,300 = 0.58×. Beta 900 ÷ 2,300 = 0.39×.
- **Airline caveat:** the air traffic liability (prepaid tickets) inflates current liabilities, so values below 1 are common and don't signal distress by themselves.

## 3. Coverage

### Interest coverage
- **In words:** how many times operating profit covers a year's interest.
- **Formula:** `EBIT ÷ gross interest expense`. EBIT is operating income. Interest is **gross**, not net of interest income.
- **Example:** Alpha 900 ÷ 300 = **3.00×**. Beta −50 ÷ 180 = **−0.28×**.
- **Edge cases:**
  - Zero interest → `not_meaningful`.
  - Negative EBIT → calculated, with an "operating loss" warning. The ratio still ranks correctly (more negative is worse).
  - EBIT below interest → warning.
- **Limitation:** it covers interest only, not principal repayment. EBIT isn't cash.

## 4. Leverage

### Total borrowings, lease liabilities, lease-adjusted debt
- **Formulas:**
  - `total borrowings = short-term borrowings + current portion of LTD + LTD` (carrying amounts)
  - `lease liabilities = current + non-current lease liabilities`
  - `lease-adjusted debt = total borrowings + lease liabilities`
- **Example:** Alpha 0 + 800 + 6,700 = **7,500**; leases 2,100; lease-adjusted 9,600. Beta 3,100; leases 1,020; lease-adjusted 4,120.
- **Missing component** → `insufficient_data`, because a partial sum would understate debt. A **reported** zero is valid.

### Net debt
- **Formula:** `total borrowings − eligible cash`
- **Example:** Alpha 7,500 − 1,300 = **6,200**. Beta 3,100 − 400 = **2,700**.
- **Edge case:** negative net debt is valid (a net cash position) and carries a warning.
- **Limitation:** it assumes all eligible cash could repay debt.

### EBITDA
- **Formula:** `EBIT + depreciation and amortization`
- **Example:** Alpha 900 + 700 = **1,600**. Beta −50 + 250 = **200**.
- **Limitation:** not cash flow. It ignores capex (large for airlines), interest, tax and working capital.

### Debt / EBITDA and net debt / EBITDA
- **In words:** roughly how many years of current EBITDA would repay the debt.
- **Formulas:** `total borrowings ÷ EBITDA`; `net debt ÷ EBITDA`
- **Example:** Alpha 7,500 ÷ 1,600 = **4.69×**, net 3.88×. Beta 3,100 ÷ 200 = **15.50×**, net 13.50×.
- **Edge case:** EBITDA ≤ 0 → `not_meaningful`. For example, 3,100 ÷ −100 = −31× would rank a loss-making airline as *less* levered than a profitable one.
- **Limitations:**
  - Very sensitive when EBITDA is small.
  - Compares one year's flow with a point-in-time stock.
  - Quarterly data will need last-twelve-months (LTM) EBITDA.

### Lease-adjusted leverage: deliberately not implemented
Operating lease cost is already deducted inside EBITDA. Dividing
(borrowings + leases) by EBITDA would penalise leases twice. The consistent
ratio uses **EBITDAR** (EBITDA + rent), and operating lease cost isn't collected
yet.

## 5. Cash flow

### Free cash flow (simplified)
- **Formula:** `operating cash flow − capital expenditure`, using the cash flow statement's net cash from operating activities and cash paid for property and equipment.
- **Example:** Alpha 1,200 − 1,000 = **200**. Beta: capex missing → **insufficient data**. A careless system would report 150.
- **Edge cases:** negative FCF → warning. Negative operating cash flow is allowed.
- **Limitations:**
  - Capex is lumpy.
  - Aircraft financed directly by lenders or lessors may never appear as capex.
  - It's one year, not a trend.

## 6. Maturity concentration

### Near-term maturity share
- **Formula:** `year-1 maturities ÷ total scheduled maturities × 100` (face amounts)
- **Example:** Alpha 800 ÷ 7,600 = **10.5%**. Beta 1,200 ÷ 3,050 = **39.3%**.

### Peak-year share
- **Formula:** `largest of years 1–5 ÷ total scheduled maturities × 100`. "Thereafter" is excluded because it spans many years. On a tie, the earliest year is reported.
- **Example:** Alpha: year 4, 1,200 ÷ 7,600 = **15.8%**. Beta: year 1, **39.3%**.
- **Edge cases:** no scheduled maturities → `not_meaningful`. Any bucket missing → `insufficient_data`.
- **Limitation:** shares ignore absolute size, so read them alongside the coverage metrics.

## 7. Calculation order

`src/debtwall/metrics/report.py` computes metrics in dependency order:

```
eligible cash ─┬─► available liquidity ─► liquidity coverage
facility headroom ┘
maturities within horizon ─► cash / liquidity coverage
total borrowings ─► net debt ─► net debt / EBITDA
EBIT + D&A ─► EBITDA ─► debt / EBITDA
```

If an upstream metric has no value, every metric that depends on it reports
`insufficient_data`.

## 8. Source data selection (Phase 4)

Details: `docs/sources_and_extraction.md`.

- **Point in time:** for a cutoff date, only records with `filing_date ≤ cutoff`
  are eligible. For each (company, metric, period) the latest eligible filing
  is used. Earlier differing values are reported as revisions. Same-day
  disagreements are unresolved conflicts, and no value is used.
- **Annual flows only:** metrics use duration facts of 350–380 days.
  Quarterly and year-to-date flows are excluded until LTM is implemented.
- **Verification before selection:** verification decisions are tied to a
  specific filing and extracted value. Rejected values are excluded.
- **Tag mapping:** ranked accepted XBRL tags per metric. Flagged tags are never
  used automatically.
- **No tag ≠ zero:** a metric without an accepted tag is missing until a
  person records a value manually, with a reason.

## 9. Benchmark rates and scenario rates (Phase 5)

Code: `src/debtwall/rates/`, `src/debtwall/data_sources/fred_client.py`.
Configuration: `config/refinancing_scenarios.toml`.

### Indicative refinancing rate

In words: the rate a company might pay on **new** debt is a risk-free market
rate for the same length of time, plus the extra yield lenders demand for this
company's credit risk.

```
indicative refinancing rate (%) = (benchmark % + benchmark shift bps / 100) + spread bps / 100
```

| Component | Source | Unit | Example |
|---|---|---|---|
| Benchmark | FRED series selected in config (default `DGS5`, the 5-year Treasury) | % | 3.84 |
| Benchmark shift | Scenario assumption | bps | +100 |
| Credit spread | Scenario assumption, or a company-specific override with cited evidence | bps | 750 |
| Result | Calculated | % | (3.84 + 1.00) + 7.50 = **12.34** |

- **Tenor matching:** new debt is assumed to be 5-year fixed-rate notes, so the
  5-year Treasury is the benchmark. Change both together.
- **Floating-rate benchmark:** existing floating debt resets against `SOFR`
  plus its contractual margin. The scenario shift is also applied to SOFR.
- **Benchmark selection at a date:** the latest non-missing observation dated
  on or before the as-of date. FRED's "." (no observation) is skipped, never
  read as zero. An observation more than `max_staleness_days` (default 7) old
  is refused.
- **Point in time:** observations dated after the as-of date are ignored. A
  value from a vintage published after the as-of date is used but flagged.
  For strict backtests, fetch with `--vintage` (FRED real-time period).
- **Negative stressed benchmark:** refused with an error, not floored at zero.
- **Spread basis:** every spread is labelled `analyst_assumption`,
  `market_index_reference` or `company_evidence`. The last two must cite a
  source and date.
- **Registry:** only registered series can be benchmarks. `DFF` (fed funds)
  and the ICE BofA spread indices are refused as benchmarks.

## 10. Refinancing stress test (Phase 6)

Code: `src/debtwall/stress_testing/engine.py`, `sensitivity.py`.

### Question answered

"If the debt maturing within the horizon must be refinanced under this
scenario, how much does annual interest cost change, and can operating
earnings and liquidity still carry it?"

### Instrument-level method (preferred)

For each debt instrument (USD millions):

| Quantity | Formula |
|---|---|
| Maturing (M) | repayments in buckets year 1..H (H = horizon, 1–5) |
| Refinanced | M × refinance share |
| Repaid from liquidity | M − refinanced |
| Remaining (R) | principal − M |
| Current rate | fixed coupon; or SOFR + margin for floating debt |
| Stressed existing rate | fixed coupon (unchanged); or SOFR + shift + margin |
| Current interest | principal × current rate |
| Stressed interest | R × stressed existing rate + refinanced × new debt rate |

The change splits into three effects that always add up:

```
incremental interest = refinancing effect        refinanced × (new rate − current rate)
                     + floating repricing effect R × (stressed existing rate − current rate)
                     + repayment effect          − repaid × current rate
```

Worked example (illustrative, from `tests/unit/test_stress_engine.py`).
Here SOFR is 5%, the shift is +100 bps, the new debt rate is 9% and 100% of
maturities are refinanced:

| Instrument | Principal | Maturing | Current | Stressed | Δ |
|---|---|---|---|---|---|
| F: fixed 5%, bullet year 1 | 1,000 | 1,000 | 50 | 1,000 × 9% = 90 | +40 |
| L: SOFR + 3%, 100 due year 1 | 500 | 100 | 500 × 8% = 40 | 400 × 9% + 100 × 9% = 45 | +5 |
| N: fixed 4%, bullet year 4 | 2,000 | 0 | 80 | 80 | 0 |
| **Total** | | | **170** | **215** | **+45** |

### Stressed interest expense and coverage

```
stressed interest expense   = REPORTED gross interest expense + incremental interest
stressed interest coverage  = EBIT / stressed interest expense
EBIT − stressed interest    (USD millions)
liquidity after repayment   = available liquidity − principal repaid from liquidity
```

Example: (200 + 45) = 245. Coverage is 600 / 245 = 2.45×, down from 3.00×.

- **Why add a change to the reported figure** instead of using our own coupon
  total: reported interest expense includes items the instrument list does
  not (amortized fees and discounts, finance-lease interest, capitalized
  interest). Adding only the *change* keeps the definition consistent with
  section 3 (gross interest expense).
- **Reconciliation flag:** if the instrument coupon total differs from reported
  interest expense by more than 20%, the result carries a warning.
- **Operating loss:** if EBIT ≤ 0, stressed coverage is `not_meaningful`.
  With a loss the ratio moves the wrong way: −50/180 = −0.28×, but −50/250 =
  −0.20× looks better although more interest is owed. Use `EBIT − stressed
  interest`, which always falls as interest rises. *Open question for review:*
  the Phase 3 baseline `interest_coverage` still reports negative values (with
  a warning). It is safe for a single company and period, but not for ranking
  companies whose interest expense differs.
- **Missing data:** instruments not collected, or a floating-rate instrument
  with no floating benchmark → the whole result is `insufficient_data`. No
  partial totals.
- **Short-term borrowings** are not stressed unless entered as an instrument.
  A warning is attached.

### Schedule-level method (fallback)

Used when only the 10-K maturity table is available (common with SEC data):

```
implied current rate = reported interest expense / total borrowings
maturing             = maturities years 1..H + short-term borrowings   (as in section 2)
```

These are the same formulas with a single "portfolio" line. Known
limitations, attached as warnings:
- the rate is an estimate;
- the fixed/floating mix is unknown, so floating repricing is not modelled;
- carrying amounts are compared with face amounts.

If maturities exceed total borrowings, the inputs are inconsistent and the
result is `insufficient_data`.

### Sensitivity and break-even

- `sensitivity_grid`: re-runs the test for every (benchmark shift, spread)
  pair. It reports stressed coverage and EBIT − stressed interest.
- `break_even_refinancing_rate`: the new debt rate at which stressed coverage
  equals a target. Stressed expense is linear in the rate r, so:
  `r = 100 × (EBIT / target − reported − other) / refinanced total`, where
  "other" is the part of the incremental interest that doesn't depend on r.
  Example: target 2.0× → r = 100 × (300 − 200 + 54) / 1,100 = **14.00%**.
  There is no answer if EBIT ≤ 0, if nothing is refinanced, or if coverage is
  below the target even at 0%.

### Run-rate, not forecast

Results are an **annualized run-rate**: they assume all refinancing in the
horizon has already happened, at today's EBIT. They are not next year's
income statement.

## 11. Screening labels (Phase 7)

Code: `src/debtwall/risk/`. Thresholds: `config/risk_thresholds.toml`.
**These thresholds are analyst choices, not banking standards.** Each one has
a written rationale, and none was tuned to any company's outcome.

### Labels

| Label | Meaning |
|---|---|
| Safe | No screening flag on the configured thresholds. **Not** "safe to lend" |
| Watch | A measure is in the warning band |
| At risk | A measure is in the risk band, or a condition (operating loss, EBITDA ≤ 0, funding gap) is bad in itself |
| Insufficient data | Could not be assessed. **Missing data never produces Safe** |

### Dimensions and default thresholds

| Dimension | Measure | Watch | At risk | Not-meaningful handling |
|---|---|---|---|---|
| Liquidity | Liquidity coverage (section 2) | < 1.5× | < 1.0× | Nothing due → Safe |
| Stressed coverage | Stressed interest coverage, `base` scenario (section 10) | < 2.5× | < 1.5× | EBIT ≤ 0 → **At risk**. No interest → Safe |
| Leverage | Borrowings / EBITDA (section 4) | > 4.0× | > 6.0× | EBITDA ≤ 0 → **At risk** |
| Concentration | Peak-year share (section 6) | > 30% | never on its own | No maturities → Safe |
| Funding gap | Liquidity after repayment, `adverse` scenario, minus optional cash buffer (default 0) | — | < 0 | — |

- **Boundary rule:** a value exactly **at** a threshold gets the better label
  (1.5× liquidity coverage is Safe, 1.0× is Watch).
- **Operating loss** is decided by EBIT's sign, not by the ratio. This settles
  the Phase 6 open question without changing the Phase 3 metric: a negative
  ratio never decides a label.

### Overall label

```
any At risk            -> At risk        (enough evidence, even with gaps)
else any Insufficient  -> Insufficient data
else any Watch         -> Watch
else                   -> Safe
```

Every label comes with a summary sentence: the flagged drivers first, then the
dimensions not assessed, then the dimensions with no flag.

### Separate views

| View | Measures | Values |
|---|---|---|
| Financial risk | The label above | Safe / Watch / At risk / Insufficient data |
| Refinancing need | Borrowings due within the horizon (USD m), and as % of available liquidity. **A size, not a risk** | Large (≥ 500 USD m by default) / Small / Unknown |
| Relationship priority | Need × risk | Large & not At risk → *Discuss refinancing*; Large & At risk → *Credit review first*; Small → *Monitor*; unknown → *Complete data first* |

### Ranked review list

Order: label severity (At risk, Insufficient data, Watch, Safe), then the
number of At-risk flags, then the number of Watch flags, then the larger
refinancing need, then company id. The order is fully deterministic.

## 12. Dashboard and reports (Phase 8)

```
data/sample CSVs ─► analysis.load_sample_dataset ─┐
dashboard controls (benchmarks, scenarios, horizon)┤
config/*.toml ─────────────────────────────────────┤
                                                    ▼
             analysis.analyse_company:  metrics (s.2–7) ─► scenario rates (s.9)
                                         ─► stress per scenario (s.10) ─► sensitivity
                                         ─► risk assessment (s.11)
                                                    ▼
                 app/dashboard.py (Streamlit)   reporting/company_note.py (HTML)
```

- The dashboard and reports **display only**. All formulas live in the tested
  modules.
- Dashboard controls change *assumptions* (benchmarks, shift, spread,
  refinance share, horizon). Changed spreads are tagged "changed by analyst" in
  their rationale.
- Benchmarks in the dashboard are hand-entered and flagged ILLUSTRATIVE until
  FRED data is wired in.
- Rounding happens only for display (`reporting/formatting.py`), half up.
  Missing values are shown as "—" or as their status, never as 0.

## 13. Point-in-time backtest (Phase 9)

Code: `src/debtwall/backtest/`. Spec: `config/backtests/<name>.toml`. Results
are recorded in `docs/backtest_findings.md`.

| Step | Rule |
|---|---|
| Select | `ingestion.point_in_time`: for each fact, the latest filing dated **on or before** the cutoff (section 8) |
| Period | `period_end` = the latest annual period whose 10-K was filed by the cutoff (for Spirit at 2023-12-31, that's FY2022) |
| Guard | `check_point_in_time`: any record filed, or benchmark observed, after the cutoff → `LookAheadError`. A benchmark vintage published after the cutoff → warning. An illustrative benchmark → the run is marked **invalid** |
| Analyse | The same `analysis.analyse_company` as the dashboard: no special backtest formulas |
| Record | `manifest.json`: every input (value, accession, filing date, validation status), config SHA-256 hashes, benchmarks with vintage, results, git commit |
| Fingerprint | SHA-256 of the canonical JSON of {spec, config hashes, inputs, benchmarks, results}. Same inputs → same fingerprint (tested). The git commit is recorded but excluded from the fingerprint |
| Outcome | Kept in a separate file. `run_backtest` has no outcome parameter, and the runner module never imports the outcome module (tested). `compare_with_outcome` runs afterwards and requires the event date to be after the cutoff |
| Robustness | Thresholds scaled ×0.8 / ×1.0 / ×1.2 ("lower is worse" multiplied, "higher is worse" divided); cash buffer; spread. A label that changes is reported as dependent on that assumption |

Wording rule: a flag before the event means "warning indicators were visible
in public data", never "the model predicted the event".
