# data/

Local data used by Debt Wall Radar. No real company data exists yet.

| Folder | Contents | Committed to Git? |
|---|---|---|
| `sample/` | Small, **fictional**, manually entered datasets for tests and demos (financial statements: Phase 1; debt, leases, facilities: Phase 2) | **Yes** |
| `reference/` | Company registry (`airlines.csv`): CIKs and their verification status | **Yes** |
| `manual/` | Figures a person read from filings (items Company Facts lacks) | **Yes**. Human work |
| `verification/` | `verification_log.csv`: verified / corrected / rejected decisions | **Yes**. Human work |
| `raw/` | Unmodified source responses (SEC JSON under `raw/sec/`, FRED JSON under `raw/fred/`), byte-for-byte, with `.meta.json` checksums | **No**. Large, and reproducible from the source |
| `processed/sec/` | Facts extracted from `raw/` by `scripts/ingest_sec.py` | **No**. Rebuilt by the script |
| `cache/` | Temporary HTTP cache | **No** |

## Rules

- **Raw stays raw.** Never edit files in `raw/`. Every correction happens in a
  later, recorded transformation step, so any number can be traced back to its source.
- **Keep provenance.** Every value keeps its source, reporting period,
  filing/publication date, unit and currency.
- **No invented values.** A missing value stays missing. It is never silently zero.
- Folders are created when the first phase that needs them is built.

## Backtest manifests (Phase 9)

`data/backtests/<name>/manifest.json` is written by `scripts/run_backtest.py`.
It is small, human-readable and **committed**: it is the reproducibility
record (inputs with accession numbers, config hashes, results, fingerprint).
