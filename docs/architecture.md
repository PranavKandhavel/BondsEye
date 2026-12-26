# Architecture

Debt Wall Radar is a modular Python application. Each layer has one
responsibility, and data flows in one direction: **sources → raw storage →
normalized records → metrics → scenarios → risk → presentation**. Financial
logic never lives in the presentation layer.

## 1. Components

| Layer | Package / file | Responsibility | Phase |
|---|---|---|---|
| Configuration | `src/debtwall/config.py`, `.env` | Secrets and paths from the environment; clear errors when missing | 0 |
| Data models | `src/debtwall/models/` | Validated records: `FinancialFact`, debt / lease / facility models, `Provenance`, company registry, verification log | 1–2, 4 |
| Normalization | `src/debtwall/normalization/units.py` | Convert to USD millions, keeping the original value and a transformation note | 1 |
| Quality | `src/debtwall/quality/` | Flag problems: balance-sheet identity, duplicates, reconciliations. They flag, never fix | 1–2, 4 |
| Data sources | `src/debtwall/data_sources/` | HTTP clients for SEC EDGAR and FRED: throttling, retries, no parsing | 4–5 |
| Ingestion | `src/debtwall/ingestion/` | Raw storage with checksums; CSV loading; XBRL extraction; FRED parsing; point-in-time selection | 1, 4–5 |
| Metrics | `src/debtwall/metrics/` | Pure ratio functions returning `MetricResult` (value, status, formula, inputs, warnings) | 3 |
| Rates | `src/debtwall/rates/` | Benchmark registry and selection; scenario rate = benchmark + shift + spread | 5 |
| Stress testing | `src/debtwall/stress_testing/` | Whole-portfolio refinancing stress; sensitivity grid; break-even | 6 |
| Risk | `src/debtwall/risk/` | Rule-based labels with drivers; need and relationship views; ranking | 7 |
| Orchestration | `src/debtwall/analysis.py` | Calls metrics → rates → stress → risk for one company; returns `CompanyAnalysis` | 8 |
| Reporting | `src/debtwall/reporting/` | Display formatting; one-page HTML note (Jinja2) | 8 |
| Dashboard | `app/dashboard.py`, `app/charts.py` | Streamlit UI and Plotly charts. Displays only | 8 |
| Backtest | `src/debtwall/backtest/` | Point-in-time run with look-ahead guard and manifest; separate outcome comparison; robustness checks | 9 |
| Configuration of assumptions | `config/*.toml` | Scenarios, thresholds, backtest specs: analyst-editable, each with a rationale | 5, 7, 9 |

## 2. Data flow

```
SEC EDGAR ──► SecClient ──► RawStore (data/raw/sec, SHA-256) ──► companyfacts extraction
                                                                    │  (XBRL tag mapping,
                                                                    │   provenance per fact)
person reading the 10-K ──► data/manual/*.csv ──────────────────────┤
verification decisions ──► data/verification/verification_log.csv ──┤
                                                                    ▼
                                        point_in_time.select_*_as_of(cutoff)
                                                                    │
FRED ──► FredClient ──► RawStore (data/raw/fred) ──► select_benchmark(as_of, vintage)
                                                                    │
data/sample/*.csv (fictional) ──► analysis.load_sample_dataset ─────┤
                                                                    ▼
             analysis.analyse_company:   metrics ─► scenario rates ─► stress (per scenario)
                                         ─► sensitivity ─► risk assessment
                                                                    │
                 ┌──────────────────────────┬────────────────────────┼───────────────────┐
                 ▼                          ▼                        ▼                   ▼
        app/dashboard.py        reporting/company_note.py   backtest.run_backtest   scripts/*.py
        (Streamlit)             (HTML note)                 (+ manifest.json)
                                                                     │
                                                   backtest.outcome (after the run only)
```

## 3. Key design rules and where they're enforced

| Rule | Enforced by |
|---|---|
| Missing is never zero | `ValueStatus`, `MetricStatus.INSUFFICIENT_DATA`, FRED "." → `None`, the "Insufficient data" label |
| Every number traces to a source | `Provenance` fields (CIK, tag, accession, URL, method, validation status) and the backtest manifest |
| Raw data is immutable | `RawStore` refuses to overwrite and checks SHA-256 on read |
| Secrets stay secret | `SecretStr`; the FRED key is never in a stored URL (tested) |
| No look-ahead | `select_*_as_of` filters by filing date; `check_point_in_time` re-checks independently and raises |
| Assumptions are visible and editable | TOML configs with required rationales; dashboard controls; ILLUSTRATIVE flags |
| Calculations are testable | Pure functions with no I/O; the dashboard and reports call `analysis.py` only |
| Borrowings ≠ leases | Separate models, metrics, chart series; leases never stressed as debt |

## 4. Technology choices

| Need | Choice | Why |
|---|---|---|
| Language | Python 3.11+ | Readable, strong data ecosystem |
| Validation | Pydantic | Type-checked records with clear error messages |
| Money | `decimal.Decimal` | No binary floating-point error in financial sums |
| HTTP | httpx | Explicit timeouts; `MockTransport` so tests need no network |
| Config | pydantic-settings, `.env`, TOML (`tomllib`) | Secrets out of code; assumptions readable by analysts |
| Storage | CSV and JSON files on disk | A small dataset, and easy to review in Git. SQLite or PostgreSQL only when volume justifies it |
| UI | Streamlit + Plotly | An analyst dashboard without a separate frontend |
| Reports | Jinja2 → HTML | Prints to PDF from any browser |
| Tests | pytest | Unit tests (hand-calculated) and integration tests (end-to-end, dashboard) |

Deliberately not used: machine learning (too few events, and less
explainable), a database server, Docker, microservices, React (CLAUDE.md
section 4).

## 5. Testing strategy

- **Unit** (`tests/unit/`): every formula with hand-calculated expected
  values; every threshold boundary; every missing-data path; HTTP clients
  with simulated responses.
- **Integration** (`tests/integration/`): an end-to-end run from a simulated
  SEC payload to a screening label, and a dashboard smoke test.
- **Demo check** (`scripts/demo_check.py`): data-quality checks plus the
  pipeline, reports and dashboard, as a PASS/FAIL list.
