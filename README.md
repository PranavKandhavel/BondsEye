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

**Phase 0 (project setup and finance foundations) is complete.** There are no
financial calculations, data ingestion or dashboard yet. Those arrive in later
phases (see `CLAUDE.md`, section 8).

What exists today:

- Python package skeleton (`src/debtwall/`)
- Configuration loading from `.env` (`src/debtwall/config.py`)
- Unit tests for configuration (`tests/unit/`)
- Glossary and Phase 0 learning notes (`docs/`)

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

## Project layout

```text
src/debtwall/       application code (one module per responsibility)
tests/unit/         fast, isolated tests
data/               local data, see data/README.md (raw downloads not committed)
docs/               glossary, learning notes, and later methodology
```

## Configuration

| Variable | Needed from | Purpose |
|---|---|---|
| `SEC_USER_AGENT` | Phase 4 | Identifies requests to SEC EDGAR, as SEC guidance requires |
| `FRED_API_KEY` | Phase 5 | Access to FRED economic data |
| `DATA_DIR` | now | Location of local data (default `data`) |

Secrets live only in `.env`, never in code or Git.
