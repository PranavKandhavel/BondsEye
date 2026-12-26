# Phase 5: FRED market data and refinancing assumptions

> Built in "speedrun" mode: read this to learn the phase on your own. Every
> number labelled *illustrative* is made up for teaching. The study order is
> at the end.

## 1. The problem in one paragraph

Phase 6 will ask: "if Alpha Air must replace $800m of maturing debt, what rate
will it pay?" Nobody can know that for certain. What we *can* do is build the
rate from two pieces. One is a market rate anyone can observe (the
**benchmark**). The other is a clearly labelled **assumption** about the
company (the **credit spread**). Then we let the analyst change either piece.
Phase 5 builds those pieces. It doesn't use them yet.

## 2. Concepts from first principles

### 2.1 Why a company pays more than the government

Lending money has two costs for the lender:
1. **Time:** the money is tied up and could have earned something elsewhere. The
   US government pays for this when it borrows. The 5-year Treasury yield is
   "the price of lending for 5 years with (almost) no default risk".
2. **Risk:** a company might not repay. Lenders charge extra for this. That
   extra is the **credit spread**.

```
what a company pays  ≈  risk-free rate for the same tenor  +  credit spread
```

*Illustrative:* 5-year Treasury 3.84%, plus a 450 bps spread for a
high-yield airline, gives ≈ 8.34%.

### 2.2 Units: percent vs basis points

- Rates are in **percent**: 3.84 means 3.84% per year.
- Spreads and shifts are in **basis points (bps)**: 1 bp = 0.01 percentage point.
  450 bps = 4.50%. Bankers use bps because spreads move in small steps
  ("spreads widened 25 bps").
- **Pitfall:** "rates rose 1%" is ambiguous. It can mean 1 percentage point
  (3.84% → 4.84%) or 1% of the rate (3.84% → 3.88%). Saying "+100 bps" removes
  the ambiguity.

### 2.3 The benchmarks we use, and what they are NOT

| Series (FRED id) | What it is | Use here | What it is NOT |
|---|---|---|---|
| `DGS5` | Yield on 5-year Treasuries | Benchmark for new 5-year fixed-rate debt | An airline's rate |
| `DGS2`, `DGS7`, `DGS10` | Same, other tenors | Pick to match the tenor of the new debt | — |
| `SOFR` | Overnight rate for cash lent against Treasury collateral | What existing **floating** loans reset against (+ margin) | A 5-year rate. (Loans usually use *Term* SOFR, which is close but not the same) |
| `DFF` | Fed funds effective rate (overnight, between banks) | **Refused** as a benchmark: policy context only | A rate for multi-year debt |
| `BAMLH0A0HYM2` etc. | ICE BofA high-yield index spread (OAS) | **Refused** as a benchmark: a *reference* for choosing a spread | Any single company's spread |

**Tenor matching:** if the new debt is 5-year, use the 5-year Treasury. Using
an overnight rate for 5-year debt mixes two different prices of time. When the
yield curve is inverted (short rates above long rates, as in 2023), that error
can be more than 1 percentage point.

### 2.4 Fed funds vs Treasury vs corporate yields

- **Fed funds:** set by central bank policy for overnight money.
- **Treasury yields:** set by the market for each tenor. They reflect expected
  future policy rates plus a term premium.
- **Corporate yields:** Treasury yield + credit spread. The spread depends on
  the company (leverage, earnings), the instrument (secured or unsecured,
  seniority) and the market mood (spreads widen in a crisis).

### 2.5 Point-in-time and vintages

FRED stores each value with a **real-time period**: the dates during which
that value was the published one. Most Treasury yields never change after
publication, but some economic series are revised. For a backtest at
2023-12-31 we want the value **as published by** that date. Fetching with
`--vintage` asks FRED (via ALFRED, its archive) for exactly that.

## 3. The formula

In words: *new debt rate = the risk-free rate for that tenor, moved by the
scenario, plus the company's assumed credit spread.*

```
indicative refinancing rate (%) = (benchmark % + shift bps / 100) + spread bps / 100
```

**Worked example (illustrative, matching `tests/unit/test_rates.py`):**

| Scenario | Benchmark | Shift | Spread | Calculation | Rate |
|---|---|---|---|---|---|
| Base | 3.84% | 0 | 450 bps | 3.84 + 0 + 4.50 | **8.34%** |
| Adverse | 3.84% | +100 bps | 750 bps | 3.84 + 1.00 + 7.50 | **12.34%** |

Try it yourself: optimistic = 3.84% − 50 bps + 300 bps = ? (Answer: 6.34%.)

## 4. Decision log: why it's built this way

| Decision | Alternatives rejected | Why |
|---|---|---|
| Rate = benchmark + spread, as separate inputs | One "airline rate" number | Lets you change market conditions and company risk independently. It also keeps observed data separate from assumptions |
| Spread is labelled with a **basis** (`analyst_assumption` / `market_index_reference` / `company_evidence`) | A bare number | An interviewer will ask "where does 450 bps come from?". The label forces an honest answer. Non-analyst bases must cite evidence or loading fails |
| Default spreads 300 / 450 / 750 bps, chosen **before** looking at outcomes | Calibrate to Spirit | Calibrating to the outcome and then "predicting" it is circular (look-ahead bias). See CLAUDE.md section 7 |
| Adverse refinance share 50% | Always 100% | Separates refinancing **availability** (will lenders lend?) from **cost** (at what rate?). A distressed company's problem is often availability |
| Benchmark shift also applies to SOFR | Only to new debt | Floating debt reprices when rates rise, even if nothing matures. Phase 6 uses this |
| Benchmark registry that **refuses** DFF and spread indices | Accept any FRED id | Turns "a Treasury yield is not a borrowing rate" into a rule the code enforces |
| Latest observation on/before date; refuse if more than 7 days stale | Use the nearest date, or interpolate | Never uses a future value (look-ahead). Stale data fails loudly |
| FRED "." → `None` | Treat as 0 | Project rule: missing is never zero. A 0% Treasury yield would be a huge error |
| Negative stressed benchmark → error | Floor at 0% | Flooring silently changes the scenario the analyst asked for |
| API key passed as a request parameter, never in the stored URL | Build the URL with the key | Raw-response metadata is written to disk. A key in it would leak if `data/` were ever shared |
| Scenarios in TOML (`config/refinancing_scenarios.toml`) | Hard-code in Python | Assumptions should be readable and editable by an analyst without touching code. `tomllib` is built into Python 3.11+ (no new dependency) |
| Reuse `RawStore` (now with a `source` folder) | A separate FRED cache | One audited caching approach (checksums, never overwritten) for all sources |

## 5. Code walkthrough (read in this order)

1. `config/refinancing_scenarios.toml`: the assumptions, in plain text.
2. `src/debtwall/data_sources/fred_client.py`: downloads bytes. Look at
   `observations_url` (vintage parameters) and `get` (key added in `params`,
   retries, errors).
3. `src/debtwall/ingestion/fred_observations.py`: JSON → `BenchmarkObservation`.
   Note `MISSING_MARKER` and `illustrative_observation`.
4. `src/debtwall/rates/benchmarks.py`: the registry (`represents` /
   `does_not_represent`) and `select_benchmark` (look-ahead and staleness rules).
5. `src/debtwall/rates/scenarios.py`: `SpreadAssumption`, `RateScenario`,
   `indicative_refinancing_rate`, `load_scenario_set`, company spread overrides.
6. `scripts/fetch_fred.py`: puts it all together against the live API.
7. Tests: `tests/unit/test_fred_client.py`, `tests/unit/test_rates.py`.

## 6. Pitfalls the code guards against (and the test that proves it)

| Pitfall | Test |
|---|---|
| API key leaking to disk | `test_key_is_sent_but_not_returned_or_stored` |
| Holiday "." read as 0% | `test_parse_turns_dot_into_none_not_zero`, `test_missing_dot_value_is_skipped_not_zero` |
| Using a value from after the as-of date | `test_picks_latest_value_on_or_before_as_of_and_skips_missing` |
| Silently using week-old data | `test_stale_observation_raises` |
| Revised data in a backtest | `test_later_vintage_is_flagged_as_possible_hindsight` |
| Using fed funds or a spread index as a benchmark | `test_policy_rate_and_unknown_series_are_rejected` |
| Spread claimed as "evidence" with no source | `test_spread_needs_rationale_and_evidence_for_non_analyst_basis` |

## 7. How to run it

```powershell
python -m pytest tests/unit/test_rates.py tests/unit/test_fred_client.py
# Needs FRED_API_KEY in .env (free). Not yet run against live FRED:
python scripts/fetch_fred.py --as-of 2023-12-31 --vintage
```

**Status:** the FRED client is tested only with simulated responses. It has
**not** been run against the live API, because no `FRED_API_KEY` is configured.

## 8. Things to check yourself

1. Get a FRED key, run `fetch_fred.py --as-of 2023-12-31 --vintage`, and look
   up the same date on the FRED website (`https://fred.stlouisfed.org/series/DGS5`).
   Do they match?
2. Are 300 / 450 / 750 bps sensible for your airlines? Look up one recent bond
   each for Delta and for Spirit in their 8-K filings (dated before the cutoff
   for Spirit), and record the result as a `company_evidence` override.
3. Is 5 years the right tenor? Check what tenors the airlines actually issued.

## 9. Interview questions

1. **Why isn't the 5-year Treasury yield Spirit's borrowing rate?**
   It prices only time, with no default risk. Spirit pays a credit spread on
   top for default risk, seniority and liquidity, and possibly fees. In
   distress the spread can be very large, or lenders may refuse altogether.
2. **Where does your 450 bps come from?**
   It's an illustrative analyst assumption in the middle of a broad high-yield
   range, labelled as such in the output. It wasn't calibrated to any outcome.
   For a real company I would replace it with evidence: a recent bond yield
   from the company, or a rating-matched index spread on the date.
3. **Why match tenors?**
   Rates differ by maturity (the yield curve). Pricing 5-year debt off an
   overnight rate mixes two prices of time. With an inverted curve that
   overstates the cost, and with a steep curve it understates it.
4. **How do you avoid look-ahead bias with market data?**
   Only observations dated on or before the cutoff are used. For strict tests
   the data is fetched as published at the cutoff (vintage). Spreads are set
   without reference to the outcome.
5. **Why are spread and refinance share separate?**
   Cost and availability are different risks. A strong company refinances at
   a higher rate. A distressed company may not be able to refinance at all,
   which no rate captures. Refinance share models that.

## 10. Gate question (answer without notes)

*Explain why a Treasury yield is not the same as an airline's actual
borrowing rate, and name three things that make two airlines' rates differ on
the same day.*
