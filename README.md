# Debt Wall Radar

An explainable screening tool for airline **debt maturities** and
**refinancing risk**. It is meant to help an analyst answer:

1. How much debt does an airline owe?
2. When does that debt mature?
3. Is available liquidity enough for upcoming maturities?
4. Can operating earnings and cash flow support financing costs?
5. What happens if maturing debt must be refinanced at higher rates?
6. Which companies deserve closer review, and why?

> This is a **screening and scenario-analysis tool**. It is not a credit
> rating, an investment recommendation, or a bankruptcy-prediction system.

## Current status

**All ten phases are built and tested** (see `CLAUDE.md` section 8). Status
in plain words:

| Area | Status |
|---|---|
| Metrics, scenarios, stress test, risk labels, dashboard, reports | Done, tested on the fictional sample |
| SEC and FRED clients | Tested with simulated responses and **run live** on 2026-12-30 (needs `SEC_USER_AGENT` and `FRED_API_KEY` in `.env`) |
| Dashboard data | **Fictional sample only**, with illustrative benchmarks |
| Spirit Airlines backtest (cutoff 2023-12-31) | **Run on real data** (2026-12-30): label *At risk* (negative EBIT/EBITDA; liquidity rated Safe on year-old data). **Provisional**: inputs not yet human-verified. See `docs/backtest_findings.md` |

What exists today:

- Configuration loading from `.env` (`src/debtwall/config.py`)
- `FinancialFact` data model with validation of periods, signs, status, filing
  dates and currency format (`src/debtwall/models/`)
- Conversion to USD millions that preserves the original values (`src/debtwall/normalization/`)
- CSV loader that reports every invalid row (`src/debtwall/ingestion/`)
- Data-quality checks: balance-sheet identity, duplicates, unreported values (`src/debtwall/quality/`)
- Debt maturity, debt instrument, lease and credit-facility models, with
  reconciliation checks against the balance sheet (`models/debt.py`, `quality/debt_checks.py`)
- Financial metrics as pure, tested functions: liquidity, coverage, leverage,
  free cash flow, maturity concentration (`src/debtwall/metrics/`). Formulas are in
  `docs/methodology.md`
- SEC EDGAR ingestion: a fair-access client, raw storage with checksums, XBRL
  tag mapping, extraction with full provenance, point-in-time selection, and a
  manual verification workflow (`src/debtwall/data_sources/`,
  `src/debtwall/ingestion/`). See `docs/sources_and_extraction.md`
- FRED client and benchmark registry; scenario rates as benchmark + shift +
  credit spread, with editable assumptions in `config/refinancing_scenarios.toml`
  (`src/debtwall/rates/`)
- Refinancing stress test across the whole debt portfolio (instrument-level,
  with a schedule-level fallback), sensitivity grid and break-even rate
  (`src/debtwall/stress_testing/`). Assumptions are listed in
  `docs/assumptions_and_limitations.md`
- Rule-based screening: Safe / Watch / At risk / Insufficient data, with a
  driver sentence for every label, separate refinancing-need and relationship
  views, and a ranked review list (`src/debtwall/risk/`). Thresholds are in
  `config/risk_thresholds.toml`
- Streamlit dashboard (`app/`) and one-page HTML company notes
  (`src/debtwall/reporting/`; samples in `docs/sample_reports/`)
- Point-in-time backtesting with a look-ahead guard, reproducible manifests,
  robustness checks and a separate outcome comparison (`src/debtwall/backtest/`)
- End-to-end and dashboard tests (`tests/integration/`), plus a demo checklist
  (`scripts/demo_check.py`)
- Sample datasets for two **fictional** airlines (`data/sample/`)
- Unit tests (`tests/unit/`), data dictionary, glossary and learning notes (`docs/`)

Try it:

```powershell
python scripts/validate_sample.py
python scripts/run_stress.py      # stress scenarios on the fictional sample (illustrative rates)
python scripts/generate_reports.py   # one-page notes -> docs/sample_reports/
streamlit run app/dashboard.py    # the dashboard (opens in your browser)
python scripts/demo_check.py      # PASS/FAIL checklist before a demo
```

## Setup (Windows, PowerShell)

Requires Python 3.11 or newer (developed on 3.12).

```powershell
# 1. Create an isolated virtual environment in the project folder
python -m venv .venv

# 2. Activate it (your prompt will show "(.venv)")
.\.venv\Scripts\Activate.ps1

# 3. Install the project in editable mode, plus development and dashboard tools
python -m pip install -e ".[dev,dashboard]"

# 4. Create your private configuration file from the template
Copy-Item .env.example .env
#    then edit .env. It is ignored by Git.

# 5. Run the tests
pytest
```

If PowerShell blocks the activation script, run this once:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Real SEC data (Phase 4)

Requires `SEC_USER_AGENT` in `.env` (an app name plus a contact email; the SEC
requires it). Then:

```powershell
python scripts/verify_companies.py   # confirm CIKs; then mark them verified in data/reference/airlines.csv
python scripts/ingest_sec.py         # download (cached) and extract; read the issues report
python scripts/sec_report.py --company SPIRIT --period-end 2022-12-31 --cutoff 2023-12-31
```

Verify material figures by adding rows to `data/verification/verification_log.csv`.
Enter items Company Facts lacks in `data/manual/`.

## FRED benchmark rates (Phase 5)

Requires `FRED_API_KEY` in `.env` (free from FRED). Then:

```powershell
python scripts/fetch_fred.py --as-of 2023-12-31 --vintage   # as published on that date
```

## Spirit Airlines backtest (Phase 9)

Follow `docs/backtest_findings.md` section 2 (credentials, CIK verification,
SEC ingestion, manual entry and verification of the FY2022 maturity table and
facilities), then:

```powershell
python scripts/run_backtest.py                    # writes data/backtests/spirit_2023/manifest.json
python scripts/run_backtest.py --compare-outcome  # only after recording the result
```

## Documentation

| Document | Contents |
|---|---|
| `docs/architecture.md` | Components, data flow, design rules |
| `docs/methodology.md` | Every formula and rule |
| `docs/assumptions_and_limitations.md` | Every assumption, and what it can get wrong |
| `docs/data_dictionary.md`, `docs/glossary.md` | Fields and terms |
| `docs/sources_and_extraction.md` | SEC data handling |
| `docs/backtest_findings.md` | Spirit backtest design, provisional results and outcome comparison |
| `docs/interview_guide.md` | Pitch, walkthrough, Q&A, resume bullets |
| `docs/learning_notes/phase_N.md` | Study notes for each phase |

## Project layout

```text
src/debtwall/
  models/           validated data structures (facts, debt, provenance, registry, verification)
  data_sources/     SEC EDGAR and FRED clients
  ingestion/        CSV loading, raw storage, XBRL extraction, point-in-time selection
  normalization/    unit conversion to USD millions
  quality/          data-quality checks (flag, never fix)
  metrics/          financial ratios (pure functions returning MetricResult)
  rates/            benchmark registry, benchmark selection, scenario rates
  stress_testing/   refinancing stress engine, sensitivity, break-even
  risk/             screening rules, labels with drivers, review ranking
  reporting/        display formatting and the one-page HTML note
  analysis.py       runs metrics -> rates -> stress -> risk for the UI and reports
  backtest/         point-in-time runner, outcome comparison, robustness checks
app/                Streamlit dashboard (dashboard.py) and Plotly charts (charts.py)
  config.py         settings from .env
config/             analyst assumptions (scenarios, risk thresholds, backtests/)
scripts/            runnable helpers (validate_sample.py, run_stress.py, fetch_fred.py, ...)
tests/unit/         fast, isolated tests
tests/integration/  end-to-end and dashboard tests
data/sample/        small fictional dataset (committed)
data/               see data/README.md (raw downloads not committed)
docs/               data dictionary, glossary, learning notes
```

## Configuration

| Variable | Needed from | Purpose |
|---|---|---|
| `SEC_USER_AGENT` | Phase 4 | Identifies requests to SEC EDGAR, as SEC guidance requires |
| `FRED_API_KEY` | Phase 5 | Access to FRED economic data |
| `DATA_DIR` | now | Location of local data (default `data`) |

Secrets live only in `.env`, never in code or Git.
