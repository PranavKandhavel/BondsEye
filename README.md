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

**Phases 0–3 are complete** (project setup; accounting foundations and
validated sample data; debt, lease and credit-facility data models; financial
metrics engine). **Phase 4** (SEC data ingestion) is implemented and tested
offline with simulated SEC responses. **Phases 5–6** (FRED benchmark rates and
refinancing scenarios; the refinancing stress-testing engine) are implemented
and tested. The FRED client has only been tested with simulated responses,
because running it live needs your `FRED_API_KEY`. Neither the SEC nor the FRED
client has been run against the live service yet. There is no risk labelling
or dashboard yet. Those arrive in later phases (see `CLAUDE.md`, section 8).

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
- Sample datasets for two **fictional** airlines (`data/sample/`)
- Unit tests (`tests/unit/`), data dictionary, glossary and learning notes (`docs/`)

Try it:

```powershell
python scripts/validate_sample.py
python scripts/run_stress.py      # stress scenarios on the fictional sample (illustrative rates)
```

## Setup (Windows, PowerShell)

Requires Python 3.11 or newer (developed on 3.12).

```powershell
# 1. Create an isolated virtual environment in the project folder
python -m venv .venv

# 2. Activate it (your prompt will show "(.venv)")
.\.venv\Scripts\Activate.ps1

# 3. Install the project in editable mode, plus development tools
python -m pip install -e ".[dev]"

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
  config.py         settings from .env
config/             analyst assumptions (refinancing_scenarios.toml)
scripts/            runnable helpers (validate_sample.py, run_stress.py, fetch_fred.py, ...)
tests/unit/         fast, isolated tests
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
