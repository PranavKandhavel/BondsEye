# Phase 3: Financial metrics engine

> A draft for you to rewrite in your own words. Full formulas are in `docs/methodology.md`.

## 1. Why ratios

Raw amounts don't compare across companies of different sizes. A ratio asks a
question: "how many times does X cover Y?" Every ratio needs:
**words first, units, numerator and denominator, and when it breaks.**

## 2. The metrics on one page (fictional sample, USD millions)

| Metric | Question | Formula | Alpha | Beta |
|---|---|---|---|---|
| Eligible cash | What cash is usable? | cash & equivalents (no restricted) | 1,300 | 400 |
| Available liquidity | Cash plus usable credit lines? | eligible cash + committed headroom | 2,800 | 400 |
| Maturities (12m) | What's due within a year? | year-1 LTD + short-term borrowings | 800 | 1,300 |
| Cash coverage | Does cash cover what's due? | eligible cash ÷ maturities | 1.63× | 0.31× |
| Liquidity coverage | Do cash and lines cover it? | available liquidity ÷ maturities | 3.50× | 0.31× |
| Interest coverage | Does EBIT carry the interest? | EBIT ÷ gross interest | 3.00× | −0.28× ⚠ |
| Debt / EBITDA | How heavy is the debt vs earnings? | borrowings ÷ EBITDA | 4.69× | 15.50× |
| Net debt | Debt after usable cash? | borrowings − eligible cash | 6,200 | 2,700 |
| Free cash flow | Cash after reinvestment? | OCF − capex | 200 | insufficient data |
| Near-term share | How much of the debt is due now? | year 1 ÷ total × 100 | 10.5% | 39.3% |
| Peak-year share | Is there a wall in years 1–5? | max(years 1–5) ÷ total × 100 | 15.8% (yr 4) | 39.3% (yr 1) |

## 3. When metrics mislead, and how the code responds

| Situation | Why it's a problem | Our result |
|---|---|---|
| EBITDA ≤ 0 in Debt / EBITDA | A negative ratio looks "less levered" | `not_meaningful` |
| Negative EBIT in interest coverage | Still ranks correctly (worse = more negative) | Calculated, with a warning |
| Zero interest / nothing due | Infinite ratio | `not_meaningful` |
| Missing capex | Assuming 0 overstates FCF (150 instead of unknown) | `insufficient_data` |
| Missing debt component | A partial sum understates debt | `insufficient_data` |
| Revolver expires inside the horizon | It can't be relied on to repay debt due later | Excluded by default (configurable) |
| Current ratio below 1 for airlines | Prepaid tickets inflate current liabilities | Calculated; documented caveat |
| Lease-adjusted debt ÷ EBITDA | Rent is already deducted in EBITDA (double count) | Not built; needs EBITDAR |

## 4. Key distinctions

- **Interest coverage ≠ ability to repay principal.** Alpha's 3.0× says nothing
  about its 800 maturity. Cash coverage (1.63×) answers that.
- **EBITDA ≠ cash.** Alpha's EBITDA is 1,600, but FCF is only 200.
- **Calculated vs not meaningful vs insufficient data** are different
  statements, and later risk labels must treat them differently.

## 5. What was built

| File | Responsibility |
|---|---|
| `metrics/result.py` | `MetricResult`, status, units, shared helpers |
| `metrics/liquidity.py` | Cash, headroom, liquidity, maturities, coverages, current ratio |
| `metrics/coverage.py` | Interest coverage |
| `metrics/leverage.py` | Borrowings, leases, net debt, EBITDA, leverage ratios |
| `metrics/cash_flow.py` | Free cash flow |
| `metrics/maturity.py` | Near-term and peak-year shares |
| `metrics/inputs.py` | Pulls one company's numbers from Phase 1–2 records (USD millions, None if missing) |
| `metrics/report.py` | Computes everything in dependency order with `MetricsConfig` |

Design choices:
- **Pure functions** (numbers in, result out) make hand-calculated tests easy and
  keep calculations out of any dashboard.
- **`MetricResult`, not bare numbers.** Formula, inputs and warnings travel with
  every value, which is the audit trail CLAUDE.md requires.
- **Rounding only for display, half up.** Python's default "banker's rounding"
  would show 1.625 as 1.62.

## 6. Interview questions

**Q1. Alpha has 3.0× interest coverage. Can it repay its 800 maturity?**
Interest coverage can't tell you. It compares EBIT to interest, not to
principal. Cash coverage (1,300 ÷ 800 = 1.63×) shows Alpha's eligible cash
covers the maturity.

**Q2. Why is Debt / EBITDA "not meaningful" when EBITDA is negative?**
The ratio turns negative and would rank a loss-making company as less levered
than a profitable one. Reporting no number, with the reason, is more honest.

**Q3. Why report negative interest coverage but not negative Debt / EBITDA?**
For coverage, a more negative value really is worse, so the ranking holds. For
leverage, a negative value reverses the ranking.

**Q4. Why exclude a revolver that expires within the horizon?**
It may be gone before the debt it's supposed to cover falls due. The
conservative default is to exclude it, with an option to include it, and the
choice is reported.

**Q5. Why not compute lease-adjusted leverage?**
EBITDA already has operating lease cost deducted. Adding leases to the
numerator without adding rent back (EBITDAR) double-counts. We don't collect
rent yet, so we show lease-adjusted debt but not that ratio.

## 7. Gate

Calculate and interpret each metric for a fictional airline of your own, by
hand, and explain when each becomes misleading.
