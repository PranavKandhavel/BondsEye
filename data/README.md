# data/

Local data used by Debt Wall Radar. No real company data exists yet.

| Folder | Contents | Committed to Git? |
|---|---|---|
| `sample/` | Small, **fictional**, manually entered datasets for tests and demos (financial statements: Phase 1; debt, leases, facilities: Phase 2) | **Yes** |
| `raw/` | Unmodified source responses (SEC filings, FRED API JSON), exactly as downloaded | **No**. Large, and reproducible from the source |
| `processed/` | Normalized, validated data derived from `raw/` | Only small samples needed for tests and demos |
| `cache/` | Temporary HTTP cache | **No** |

## Rules

- **Raw stays raw.** Never edit files in `raw/`. Every correction happens in a
  later, recorded transformation step, so any number can be traced back to its source.
- **Keep provenance.** Every value keeps its source, reporting period,
  filing/publication date, unit and currency.
- **No invented values.** A missing value stays missing. It is never silently zero.
- Folders are created when the first phase that needs them is built.
