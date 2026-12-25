# Phase 4: SEC data ingestion

> A draft for you to rewrite in your own words. Operational detail is in
> `docs/sources_and_extraction.md`.

## 1. The problem

Real analysis needs official data that can be traced to its source. The hard
parts are choosing the right number, knowing **when it became public**, and
knowing what **can't** be downloaded cleanly.

## 2. Filings and identifiers

| Form | Content | Deadline (largest filers) |
|---|---|---|
| 10-K | Annual, audited, with notes (debt note) | 60 days after year end |
| 10-Q | Quarterly (Q1–Q3), reviewed | 40 days after quarter end |
| 8-K | Major events | 4 business days |
| 10-K/A, 10-Q/A | Amendments | |

- **Accession number** (`0001498710-23-000012`): identifies one filing. Stored with every fact.
- **CIK:** the permanent SEC ID. **Ticker:** a changeable trading label.
  Everything is keyed on CIK, which matters for Spirit after its bankruptcy process.

## 3. XBRL

Numbers in filings carry tags from the US GAAP taxonomy. Our metric → tag
mapping is an **analytical decision**:
- Ranked accepted tags. Names change over time (e.g. `InterestExpense` →
  `InterestExpenseNonoperating`).
- Flagged tags mean something else: `LongTermDebtAndCapitalLeaseObligations`
  includes finance leases, and `CashCashEquivalentsRestrictedCash…` includes
  restricted cash.
- **Dimensional facts** (per instrument, per facility) and **custom tags** aren't
  in Company Facts, so they need manual extraction.

## 4. Filing date vs period end, and the `fy` trap

- `end` (and `start`) say which period a fact describes. `filed` says when it became public.
- The same value appears in several filings: a FY2022 balance is repeated in the FY2023 10-K.
- `fy`/`fp` describe the **filing**: that repeated FY2022 balance has `fy=2023`.
  Never use `fy` to identify a period.

## 5. Point-in-time selection

**Rule:** for each fact, use the latest filing made **on or before** the cutoff.

| Situation (cutoff 2023-12-31) | Result |
|---|---|
| FY2023 10-K filed Feb 2024 | Invisible: not public yet |
| Q3 2023 10-Q filed Oct 2023 | The latest balance sheet available |
| 10-K/A filed Apr 2023 correcting FY2022 | Used from Apr 2023 onward; the original value is listed as a revision |
| FY2022 restated in the FY2023 10-K | Not used at this cutoff (the restatement wasn't public). Used for cutoffs after Feb 2024 |
| Two same-day filings disagree | Unresolved conflict: no value chosen |

> **Correction to my Phase 4 teaching message:** I wrote that a backtest must
> use the value "as originally reported". The precise rule is "as reported in
> the latest filing **available at the cutoff**". A restatement filed *before*
> the cutoff was public information and is used. One filed *after* is not.

**Annual vs quarterly:** 10-Qs report 3-month and year-to-date flows. The
metrics use full-year flows only (350–380 days). The backtest will need **LTM**
flows (FY + YTD − prior YTD), to be built in Phase 9.

## 6. Human verification

Extraction proposes; a person verifies against the filing. Each material
figure gets **verified**, **corrected** (new value + reason) or **rejected**
(reason), with a document location. Decisions apply only if they match the
exact extracted value and filing. Rejected values are excluded from analysis.

**No tag ≠ zero.** If a company has no short-term borrowings line,
extraction finds nothing, and the metrics say "insufficient data". An analyst who
reads the balance sheet can record a **reported zero** in
`data/manual/manual_facts.csv`, with the reason and accession number.

## 7. What was built

| Component | File |
|---|---|
| Provenance fields on all records | `models/provenance.py` |
| Company registry model and data | `models/company.py`, `data/reference/airlines.csv` |
| SEC client (User-Agent, throttle, retry) | `data_sources/sec_client.py` |
| Raw storage with checksums, cache | `ingestion/raw_store.py` |
| Tag mapping | `ingestion/xbrl_mapping.py` |
| Extraction | `ingestion/companyfacts.py` |
| Point-in-time selection, annual filter | `ingestion/point_in_time.py` |
| Verification model and application | `models/verification.py`, `quality/verification.py` |
| Pipeline | `ingestion/sec_pipeline.py` |
| Scripts | `verify_companies.py`, `ingest_sec.py`, `sec_report.py` |

## 8. Interview questions

**Q1. Where did this cash figure come from?**
From the SEC Company Facts API, tag `CashAndCashEquivalentsAtCarryingValue`,
reported in the 10-K with accession number X, filed on date Y. It was converted
from dollars to USD millions, selected because it was the latest filing before
the cutoff, and verified against page Z of the 10-K (or still flagged as unverified).

**Q2. Why key on CIK instead of ticker?**
CIKs never change. Tickers change with mergers and delistings, and a bankrupt
company can lose its listing while its filings remain under the same CIK.

**Q3. What is look-ahead bias, and how does your code prevent it?**
Using information that wasn't public at the analysis date. Every record carries
its filing date, and selection ignores anything filed after the cutoff,
including the annual report for a year that had already ended.

**Q4. Why not just trust the XBRL data?**
Tags can be ambiguous (debt including leases), missing (no tag isn't the same
as zero), custom or dimensional (absent from Company Facts). The HTML filing is
the authority, so material figures are verified by a person and the decision is logged.

**Q5. How do you handle restatements and amendments?**
All versions are kept. At a cutoff, the latest version filed by then is used.
Earlier differing values are listed as revisions, and same-day disagreements
are left unresolved for a person.

## 9. Gate

Pick one displayed number and explain, without notes, where it came from
(source, tag, filing, date), how it was normalized, why that version was
selected for the cutoff, and how it was checked.
