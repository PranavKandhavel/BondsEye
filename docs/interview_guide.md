# Interview guide: Debt Wall Radar

> For you, the student. Practise saying these answers aloud in your own words.
> Everything here describes **what is actually built**. Where something isn't
> done yet (human verification of the Spirit inputs), the guide says so. Say it the same way in an
> interview.

## 1. The 60-second pitch

"Debt Wall Radar is a screening tool for airline refinancing risk. For each
airline it answers six questions: how much debt, when it matures, whether
liquidity covers what's coming due, whether earnings cover interest, what
happens if maturing debt is refinanced at higher rates, and which companies
deserve a closer look and why.

It pulls reported data from SEC filings with full source tracking. Benchmark
rates come from FRED. It stress-tests refinancing across the whole debt
portfolio and applies five transparent rules that give a label like *Watch* or
*At risk*, always with the reason. It's deliberately a screening tool, not a
credit rating. I built a point-in-time backtest for Spirit Airlines as of
December 2023 that guards against look-ahead bias. On information public at
that date it labels Spirit *At risk*, because it was losing money at the
operating level, while rating its near-term liquidity as fine. That's
provisional until I finish verifying the inputs against the filing."

## 2. Walkthrough, layer by layer (5 minutes)

| Say | Evidence you can show |
|---|---|
| **Business problem:** a profitable company can still fail if a large maturity arrives when it can't refinance | `docs/learning_notes/phase_0.md` |
| **Data:** SEC Company Facts (XBRL) with CIK, tag, accession number and filing date per number; manual entry for maturity tables, with a verification log | `ingestion/`, `docs/sources_and_extraction.md` |
| **Accounting:** EBIT vs EBITDA vs operating cash flow; borrowings vs leases; restricted cash excluded | `docs/data_dictionary.md`, `metrics/` |
| **Metrics:** each returns value + status + formula + inputs; missing → insufficient data; negative EBITDA → not meaningful | `metrics/result.py` |
| **Rates:** benchmark (Treasury tenor-matched, or SOFR) + assumed spread; a Treasury yield is never called a borrowing rate | `rates/` |
| **Stress:** whole portfolio; change split into refinancing, floating repricing and repayment effects; added to *reported* interest | `stress_testing/engine.py` |
| **Risk:** five rules, worst-of, drivers in a sentence; missing data never gives Safe | `risk/` |
| **Presentation:** dashboard and one-page note; no formulas in the UI | `app/`, `reporting/` |
| **Backtest:** point-in-time, look-ahead guard, manifest with fingerprint, outcome kept separate | `backtest/` |
| **Testing:** hand-calculated unit tests, end-to-end test, dashboard smoke test, demo checklist | `tests/`, `scripts/demo_check.py` |

## 3. Formula cheat sheet (with the sample numbers)

| Metric | Formula | Alpha (fictional) | Watch out for |
|---|---|---|---|
| Eligible cash | cash & equivalents (excluding restricted) | 1,300 | Operating cash needs |
| Available liquidity | eligible cash + undrawn committed facilities | 1,300 + 1,500 = 2,800 | Facility conditions; expiry within the horizon |
| Liquidity coverage | liquidity / borrowings due within the horizon | 2,800 / 800 = 3.50× | State the horizon |
| Interest coverage | EBIT / gross interest expense | 900 / 300 = 3.00× | Ranks backwards when EBIT < 0 |
| Debt / EBITDA | borrowings / (EBIT + D&A) | 7,500 / 1,600 = 4.69× | Not meaningful if EBITDA ≤ 0; leases excluded |
| Free cash flow | operating cash flow − capex | 200 | Capex timing (aircraft deliveries) |
| Scenario rate | (benchmark + shift) + spread | 3.80% + 0 + 4.50% = 8.30% | The spread is an assumption |
| Incremental interest | Σ refinancing + floating repricing + repayment effects | 5.25 + 22.50 = 27.75 | Applies to the whole portfolio, not just maturing debt |
| Stressed coverage | EBIT / (reported interest + increment) | 900 / 327.75 = 2.75× | Run-rate, with EBIT held constant |

## 4. Likely questions with model answers

**Business and credit**
1. *Why can a profitable company fail?* Profit isn't cash, and principal
   isn't interest. A company can cover its interest comfortably and still be
   unable to repay a $1bn bond if markets are shut and its cash is lower than
   the maturity.
2. *Why airlines?* They're capital-intensive and cyclical, with large fleet
   debt and leases, high fixed costs, and exposure to fuel and demand shocks.
   Their refinancing risk is real and well documented.
3. *Two airlines with the same total debt. Why might their risk differ?*
   The maturity profile (a wall next year vs spread over ten years),
   liquidity, secured vs unsecured debt, fixed vs floating rates, earnings,
   and market access.
4. *Refinancing need vs refinancing ability?* Need is how much is due.
   Ability is whether lenders will lend, and at what rate. My adverse scenario
   separates them: the refinance share is ability, the spread is cost.

**Data and accounting**
5. *Where does a number on your dashboard come from?* For SEC data: the XBRL
   tag in a specific filing (accession number, filing date), converted to USD
   millions with the original value kept, then point-in-time selected and
   verified if material. The manifest lists it.
6. *Why enter the maturity table by hand?* Company Facts often lacks some
   buckets (e.g. "thereafter") or the instrument detail. Debt notes are tables
   in the filing text. I enter them with their source and verify them, rather
   than guess.
7. *Why exclude leases from borrowings?* They're different obligations with
   different refinancing mechanics. I show them separately so the user can
   take a broader view without double counting.
8. *Restricted cash?* It's excluded from eligible cash, because it isn't
   available to repay debt.

**Model**
9. *Why add the change to reported interest instead of recalculating it?*
   Reported interest includes fees, discount amortization and lease interest
   that I can't see per instrument. Adding only the change keeps the
   definition consistent. I flag large gaps between the coupon total and the
   reported figure.
10. *Why is the Treasury yield not Spirit's rate?* It prices time without
    default risk. Spirit pays a credit spread on top, and in distress it may
    not be able to borrow at all.
11. *Where does 450 bps come from?* It's an illustrative analyst assumption,
    labelled as such and editable, set before the backtest. For a real
    company I'd replace it with evidence: a recent bond yield, or a
    rating-matched index spread.
12. *Why is "Safe" not a rating?* It means only "no rule triggered". A
    rating includes qualitative analysis, projections and a committee.
13. *Why rules and not machine learning?* Airline defaults are rare. Rules
    can be explained in a sentence and audited. The project brief requires
    transparency first.
14. *What does your model miss?* Recent cash burn (annual data only),
    operating disruptions, strategic events, covenants, lender willingness
    (assumed only), and collateral detail.

**Backtest**
15. *How do you avoid look-ahead bias?* Selection by filing date, not period
    end; an independent guard that refuses any post-cutoff input; FRED data
    fetched as of the cutoff; the outcome in a separate file the runner can't
    read; thresholds fixed beforehand, with config hashes recorded.
16. *If the model flagged Spirit, did it predict the bankruptcy?* No. One
    case, no base rate of false positives, and the project was designed
    knowing the outcome. At most it shows the warning signs were visible in
    public data.
17. *What's the result?* "On data public by 31 Dec 2023, the screen said
    *At risk*, 323 days before the Chapter 11 filing. The drivers were an
    operating loss of about $600m and negative EBITDA, so interest wasn't
    covered even before any refinancing stress. But it rated liquidity
    *Safe* (4.9x near-term maturities), because it used year-old FY2022 cash.
    The Q3 2023 10-Q, already public, showed liquidity down about $520m, GTF
    engine groundings and a pending merger: things my annual-only design
    missed. The label held under every sensitivity check. The inputs are
    still being verified by hand, so I call it provisional."

**Engineering**
18. *How do you know your numbers are right?* Every formula has a unit test
    with a hand-calculated answer. There's an end-to-end test from a simulated
    SEC payload to a label, the UI doesn't calculate, and `demo_check.py`
    verifies the demo.
19. *Why Decimal?* Binary floats can't represent 0.1 exactly. In financial
    sums those errors accumulate and break reconciliations.
20. *How would you scale it?* Move to SQLite, then PostgreSQL, once there are
    many companies and periods; schedule the ingestion; add LTM figures and
    peer groups. Not before the data model is stable.

## 5. Resume bullets (completed work only)

- Built **Debt Wall Radar**, a Python tool that screens airline refinancing
  risk from SEC XBRL filings and FRED benchmark rates. Every figure carries its
  source (CIK, XBRL tag, accession number, filing date) and its verification
  status.
- Implemented a whole-portfolio refinancing **stress test**: benchmark +
  credit-spread scenarios, a three-way breakdown of incremental interest,
  floating-rate repricing, a sensitivity grid and a break-even rate. Covered by
  hand-calculated pytest unit tests.
- Designed a configurable, **rule-based screening framework** (liquidity,
  stressed coverage, leverage, maturity concentration, funding gap) that
  explains every label in plain language and never treats missing data as safe.
- Built a **point-in-time backtesting** framework with a look-ahead guard,
  reproducible run manifests (SHA-256 fingerprints) and an outcome comparison
  kept separate, as preparation for a Spirit Airlines 2023 case study.
- Delivered a **Streamlit/Plotly dashboard** and one-page analyst notes, with
  financial logic kept out of the UI.

Don't claim a Spirit result on your resume until every input in
`docs/backtest_findings.md` section 7 is verified by you.

## 6. Mock interview (the Phase 10 gate)

Ask a friend (or ask Claude) to play the interviewer, in this order. Answer
without notes.
1. Explain the business problem to a non-specialist.
2. Pick Beta in the dashboard. Explain every driver behind its label.
3. Walk through the base scenario for Alpha, from rate to coverage.
4. Where does Alpha's 300 interest expense come from, and how was it checked?
5. Why is Alpha's label sensitive to the thresholds? (Hint: leverage 4.69×
   against the 4.0× line. At ×0.8 strictness the line is 5.0×.)
6. How does the backtest prevent look-ahead bias?
7. What would make you distrust the model's output for a real airline?
8. What would you build next, and why?
