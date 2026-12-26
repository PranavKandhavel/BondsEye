# Phase 9: Historical backtesting and validation

> Built in "speedrun" mode. **The machinery is built and tested; the real
> Spirit run is not done yet.** See `docs/backtest_findings.md` for the steps.

## 1. The problem in one paragraph

Does the screen raise warnings *before* trouble arrives? To check, we
pretend it's 31 December 2023, give the model **only** what was public on
that date, and see what it says. Then, separately, we compare that with what
actually happened (Spirit's Chapter 11 filing in November 2024). The hard part
isn't running the model. It's making sure no information from after the
cutoff leaks in.

## 2. Concepts

### 2.1 Point-in-time data

Each fact has two dates: the **period end** (what it describes) and the
**filing date** (when the public could see it). FY2023 results describe
2023, but were filed in February 2024, so they were **invisible** on
31 Dec 2023. The backtest therefore uses FY2022 (10-K filed early 2023).

| Information | Public by 31 Dec 2023? |
|---|---|
| FY2022 10-K (filed Feb 2023) | Yes: used |
| A 10-K/A amending FY2022, filed Apr 2023 | Yes: replaces the original |
| Q3 2023 10-Q (filed Oct/Nov 2023) | Yes, but quarterly: not used (no LTM yet) |
| FY2023 10-K (filed Feb 2024) | No |
| A FY2022 restatement inside the FY2023 10-K | No |
| The November 2024 bankruptcy | No: outcome only |

### 2.2 Look-ahead and hindsight bias

- **Look-ahead bias:** a post-cutoff number slips into the inputs. For
  example, using the restated FY2022 EBIT that first appeared in 2024.
- **Hindsight bias:** you design the rules, choose thresholds or pick the case
  *because* you know it failed. A backtest can be technically clean and still
  biased this way.

### 2.3 What one backtest can prove

A flag before failure shows the warning signs were **visible**. It doesn't
prove predictive power. For that you need many companies, including the ones
flagged that did *not* fail (false positives), to estimate how often a flag
is right.

## 3. How the code prevents leakage (four layers)

1. **Selection** (Phase 4): `select_facts_as_of(cutoff)` keeps the latest
   filing on or before the cutoff for each fact.
2. **Guard** (Phase 9): `check_point_in_time` checks independently that
   every record has `filing_date ≤ cutoff`, and every benchmark is
   `observation_date ≤ cutoff`. Otherwise it raises `LookAheadError`.
3. **Vintage:** FRED data is fetched as published on the cutoff date. An
   illustrative benchmark marks the run **invalid**.
4. **Outcome separation:** the outcome lives in its own file. `run_backtest`
   has no outcome parameter, and the runner module never imports the outcome
   module. Both are checked by tests.

## 4. Worked example (end-to-end test on synthetic "Fixture Air")

`tests/integration/test_end_to_end.py`, cutoff 2023-12-31:
- FY2022 EBIT was **400** in the original 10-K and restated to 380 in the
  FY2023 10-K (filed 2024-02-14). **400 is used.**
- Current debt was 800 in the 10-K and corrected to **820** by a 10-K/A filed
  2023-04-01, before the cutoff. **820 is used.**
- The "thereafter" maturity bucket was untagged, so it was entered by hand
  with its accession number.
- Result: liquidity (1,300 + 500) / 800 = 2.25×, no flag. Leverage 7,520 / 500
  = 15.04×, At risk. The stress used the schedule-level method (no instrument
  terms), with an estimated rate.
- Outcome comparison: the flag came 323 days before the (synthetic) event. The
  wording says "visible", not "predicted".

## 5. Sensitivity: is the label robust?

`backtest/sensitivity.py` re-labels the company with thresholds scaled ×0.8 /
×1.0 / ×1.2, with a cash buffer, and with different spreads. On the fictional
sample, **Alpha's Watch label isn't robust**. At ×0.8 strictness the leverage
Watch line moves from 4.0× to 5.0×, and Alpha (4.69×) becomes Safe. That's
exactly what to report: "the Watch label depends on the leverage threshold."

## 6. Decision log

| Decision | Alternatives rejected | Why |
|---|---|---|
| Assess FY2022 annual figures | Use Q3 2023 10-Q data | Phase 4 only supports annual flows. Mixing a Q3 balance sheet with FY2022 earnings would be inconsistent. Staleness is documented as a key limitation |
| Independent guard after selection | Trust the selection | Defence in depth. A bug or a manual entry with a late filing date gets caught loudly |
| Outcome in a separate file; comparison as a separate step | Put the outcome in the spec | It's structurally impossible to use the outcome as an input, and a test checks this |
| The spec refuses an `[outcome]` section | Ignore it | Prevents accidentally mixing them later |
| Manifest + SHA-256 fingerprint | Just print the results | Reproducible and auditable: the same inputs give the same fingerprint. Changed inputs are detected on rerun |
| Git commit recorded but excluded from the fingerprint | Include it | A refactor that doesn't change any number shouldn't count as a different result |
| Illustrative benchmarks allowed only as an "invalid" rehearsal | Forbid entirely | Useful for practising offline, but it can never be mistaken for a finding |
| No real Spirit numbers entered | Type them from memory | Project rule: never fabricate, never claim a source that wasn't used |
| Careful statement wording, generated in code | Free text | "Visible", never "predicted". The caveats always include "one case, no base rate" |

## 7. Code walkthrough

1. `config/backtests/spirit_2023.toml` and `spirit_2023_outcome.toml`.
2. `src/debtwall/backtest/runner.py`: `BacktestSpec`, `BacktestInputs`,
   `check_point_in_time`, `backtest_dataset`, `run_backtest` and the manifest.
3. `src/debtwall/backtest/outcome.py`: `FACTOR_CHECKLIST`, `compare_with_outcome`.
4. `src/debtwall/backtest/sensitivity.py`: threshold, buffer and spread checks.
5. `scripts/run_backtest.py`: the full real-data workflow.
6. Tests: `tests/unit/test_backtest.py`, `tests/integration/test_end_to_end.py`.

## 8. Your to-do list to finish this phase

1. Configure `.env`, verify the CIK, and ingest Spirit.
2. Enter and verify the FY2022 maturity table and facilities (filed ≤ 2023-12-31).
3. Decide the cash buffer **before** running (see assumptions F.2).
4. Run, then write sections 3–4 of `docs/backtest_findings.md`. Only then run
   `--compare-outcome` and write section 5.
5. Verify the outcome date against Spirit's 8-K and cite it in the outcome file.

## 9. Interview questions

1. **What is look-ahead bias, and how did you prevent it?** Using information
   that wasn't yet public. I prevent it with selection by filing date, an
   independent guard that raises on any later input, FRED vintages, and an
   outcome file the model can't read.
2. **Why FY2022 and not FY2023 for a December 2023 test?** FY2023 was only
   filed in 2024. Using it would be look-ahead.
3. **What's the weakness of using FY2022?** It's a year old at the cutoff.
   Deterioration during 2023 is missed. LTM figures from the 10-Qs would fix
   this.
4. **If the screen flagged Spirit, what would you claim?** That the warning
   indicators were visible in public data at the cutoff, and which ones. Not
   prediction: it's one case with no false-positive rate.
5. **How is the run reproducible?** A manifest with every input and its
   accession number, config hashes, benchmark vintages and a fingerprint.
   Rerunning gives the same fingerprint unless something changed.

## 10. Gate question

*Explain whether the model identified warning signs, what it missed, and
why the result must not be described as proof of bankruptcy prediction.*
(Answerable in full only after the real run. Until then, explain how the
design guarantees an honest answer.)
