# Phase 8: Dashboard and analyst reports

> Built in "speedrun" mode: read this to learn the phase on your own. Data
> flow: `docs/methodology.md` section 12.

## 1. The problem in one paragraph

A correct model that nobody can read is useless. Phase 8 presents the
results the way a credit analyst communicates them: **conclusion first, then
evidence, then assumptions and sources**. A Streamlit dashboard lets the user
explore and change assumptions, and a one-page HTML note can be sent to
someone else.

## 2. Concepts

### 2.1 How analysts communicate

1. **Conclusion first.** "Beta: At risk — credit review first." A busy reader
   may stop there.
2. **Drivers with numbers.** "Liquidity covers 0.31× of what's due (At risk
   below 1.0×)."
3. **Evidence.** Metrics table, maturity schedule, scenarios.
4. **Assumptions and sources.** What's a fact, what's assumed, and where each
   number came from.
5. **Disclaimer.** What the output isn't.

The company note follows exactly this order.

### 2.2 Facts vs assumptions vs outputs, on screen

| Type | Example | How it's shown |
|---|---|---|
| Reported fact | Total borrowings 7,500 | "Reported position and metrics" table, with the as-of and filing dates |
| Assumption | Spread 450 bps, SOFR 4.30% | Sidebar ("analyst assumption"), the "ILLUSTRATIVE" flag, rationale text |
| Scenario output | Stressed coverage 2.75× | "Scenario outputs, annual run-rate" table |

### 2.3 Choosing charts

| Question | Chart | Why this form |
|---|---|---|
| When does the debt fall due? | Grouped bars per year: debt principal vs lease payments | Comparing magnitudes across ordered periods. Bars are kept side by side, never stacked, because borrowings and leases must not be added together |
| Whose wall is worse? | Grouped bars, one colour per company | Colour follows the company. Filtering doesn't repaint the survivors |
| How sensitive is coverage to rates? | Heatmap: benchmark shift × spread | Two inputs, one output. A single blue hue for magnitude, with values in each cell |
| What's the label? | Text badge: icon + word + status colour | Colour never carries meaning alone (colour-blind readers, printing) |

Design rules applied (from the data-visualisation guidance): one y-axis only;
categorical colours in a fixed order (blue, then orange); status colours
(green, amber, red) reserved for labels; thin bars with a gap; a hover tooltip
on every bar and cell; a table view under every chart. "After year 5 (all)" is
labelled that way because it spans many years and isn't comparable to a
single year.

## 3. Architecture: why the dashboard has no formulas

```
dashboard.py  ──►  analysis.analyse_all  ──►  metrics / rates / stress / risk  (tested)
     │                                                ▲
     └── controls only change ASSUMPTIONS ────────────┘
company_note.py ──► same analysis objects ──► Jinja2 template ──► HTML
```

If a formula lived in `dashboard.py`, it couldn't be unit tested, and the
report could disagree with the screen. With one orchestration function
(`analysis.py`), the screen, the report and the tests all use the same numbers.

## 4. How to run and demo it

```powershell
pip install -e ".[dev,dashboard]"
streamlit run app/dashboard.py
python scripts/generate_reports.py      # docs/sample_reports/ALPHA.html, BETA.html
```

**Suggested 3-minute demo script:**
1. **Ranked review list:** Beta first (At risk, credit review first), then
   Alpha (Watch, discuss refinancing). Read Beta's summary sentence aloud.
2. **Company analysis → Beta:** the maturity chart shows the year-1 wall.
   Point out the risk-driver table, the scenario table (adverse interest *falls*
   but liquidity goes to −200), and the heatmap (in dollars, because EBIT < 0).
3. **Sidebar:** raise the base spread to 2,000 bps. Alpha's stressed coverage
   falls below 2.5×, and a second Watch driver appears. Assumptions drive
   results.
4. **Method & sources:** thresholds with rationales, and the disclaimer.
5. **Download** the one-page note.

## 5. Decision log

| Decision | Alternatives rejected | Why |
|---|---|---|
| Streamlit, single page with tabs | React + FastAPI; multi-page app | CLAUDE.md stack. Four tabs fit one script. No new infrastructure |
| `analysis.py` orchestration module | Calculations in the dashboard | Testable, and the dashboard and reports can't disagree |
| HTML note via Jinja2 | PDF library | HTML prints to PDF from any browser. No heavy dependency. CLAUDE.md: "PDF only when needed" |
| Dashboard controls change assumptions only | Let users edit reported data | Reported facts must trace to sources. Assumptions are meant to be changed |
| Changed spreads tagged "changed by analyst" | Silent override | The audit trail shows the assumption differs from the configured one |
| Illustrative benchmarks typed in the sidebar | Call FRED on every page load | No API key yet, and an offline demo is reliable. Results carry an ILLUSTRATIVE flag |
| Streamlit and Plotly as an optional `dashboard` extra; Jinja2 as core | All core | The engine and reports work without the UI packages |
| Smoke test with Streamlit `AppTest` | No UI test | Catches crashes when a slider moves. Calculations are tested separately |

## 6. Code walkthrough

1. `src/debtwall/analysis.py`: `load_sample_dataset`, `illustrative_market_inputs`,
   `with_scenario_changes`, `analyse_company` (the whole pipeline) and the
   `CompanyAnalysis` object.
2. `src/debtwall/reporting/formatting.py`: display rounding, "—" for missing,
   icons and colours for labels.
3. `src/debtwall/reporting/company_note.py` and `templates/company_note.html.j2`: the note.
4. `app/charts.py`: the three Plotly figures.
5. `app/dashboard.py`: controls, tabs, tables, download button.
6. Tests: `tests/unit/test_reporting.py` and `tests/integration/test_dashboard.py`.

## 7. Limitations

- Only the fictional sample is wired in. Connecting Phase 4 SEC output and
  Phase 5 FRED data to the dashboard is still to do (it naturally comes with
  the Phase 9 backtest).
- Benchmarks are user-typed illustrative values.
- Light theme only. No accessibility texture fills for printing the charts.

## 8. Interview questions

1. **Walk me through your dashboard.** Ranked list first: who to review and
   why. Then a company page with drivers, the maturity wall, metrics, scenarios
   and sensitivity. Every assumption sits in the sidebar, and every output says
   whether it's a fact, an assumption or a scenario result.
2. **Why are leases not stacked on top of debt in the chart?** They're
   different obligations. Borrowings are refinanced in debt markets, while
   leases are renegotiated with lessors. Adding them would also double count
   against the lease-adjusted view.
3. **How do you know the dashboard numbers are right?** The dashboard doesn't
   calculate. It shows results from modules with hand-calculated unit tests.
   The report uses the same objects, so they can't disagree.
4. **What does "Safe" mean on your screen?** No screening flag on the
   configured thresholds. It doesn't mean "safe to lend". The disclaimer is on
   every page and report.
5. **What would you add for a real bank?** Real SEC/FRED data with source
   links on every number, a peer-group view, history over several periods,
   analyst override with a recorded reason, and access control.

## 9. Gate question

*Demo the app and explain, without the code, the financial meaning of every
chart and label on Beta's page, including why its adverse interest falls
while the risk rises.*
