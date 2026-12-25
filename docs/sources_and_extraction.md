# Sources and extraction notes

How real company data enters Debt Wall Radar, and how every number can be
traced back to a filing. This describes what is **implemented** as of Phase 4.

## 1. Source: SEC EDGAR

| Endpoint | Used for | Saved under |
|---|---|---|
| `https://data.sec.gov/submissions/CIK##########.json` | Confirming each CIK (name, tickers, fiscal year end, filings) | `data/raw/sec/submissions/CIK…/` |
| `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | Every non-dimensional XBRL fact the company has filed | `data/raw/sec/companyfacts/CIK…/` |
| `https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/<accession>-index.htm` | Human verification: link stored with every fact | not downloaded |

**Access rules followed:** a User-Agent with contact email (from `.env`,
never logged); at most 5 requests a second (the SEC limit is 10); retries with
exponential back-off on 429 and 5xx, honouring `Retry-After`; downloads are
cached and not repeated unless `--refresh` is passed.

## 2. Data flow

```
SEC API ──► raw JSON (byte-for-byte + SHA-256)          data/raw/sec/            [not committed]
        ──► extraction (tag mapping, validation)         data/processed/sec/      [not committed]
              └─ issues report: flagged tags, gaps, rejected values
manual entries (items Company Facts lacks)               data/manual/             [committed]
verification decisions                                   data/verification/       [committed]
        ──► apply verifications ──► select as of cutoff ──► annual periods ──► metrics
```

## 3. Company registry (`data/reference/airlines.csv`)

| Company | CIK | Role | Status |
|---|---|---|---|
| Spirit Airlines | 0001498710 | Case study | **Unverified.** Entered from memory |
| Southwest Airlines | 0000092380 | Comparator | **Unverified.** Entered from memory |

Ingestion **refuses** a company whose CIK is unverified. To verify, run
`scripts/verify_companies.py` and compare the SEC's name, tickers and fiscal
year end with the registry. If they match, set `cik_verification=verified`
and `verified_on`. Tickers are labels only. Spirit's may no longer be listed.

## 4. Extraction rules

1. **Forms:** only 10-K, 10-K/A, 10-Q and 10-Q/A observations are used.
2. **Units:** only `USD`. Values are whole dollars (`scale = units`).
3. **Periods:** identified by `start`/`end` dates, never by the payload's
   `fy`/`fp`, which describe the filing (they're kept in `notes`).
4. **Tag mapping** (`src/debtwall/ingestion/xbrl_mapping.py`):
   - Accepted tags are ranked. Per period, the highest-ranked tag with a value wins.
   - Flagged tags (e.g. debt including finance leases, cash including
     restricted cash) are **never used automatically**. They're listed in the
     issues report.
   - Lease liabilities sum operating + finance components from the same filing.
     A missing component is reported.
5. **Validation:** every value passes the Phase 1–2 model rules. Rejected values
   (e.g. a negative capex) go to the issues report rather than stopping the run.
6. **Every observation from every filing is kept.** Choosing one is the
   point-in-time step.

## 5. Point-in-time selection

For a cutoff date: only records with `filing_date ≤ cutoff` count. For each
(company, metric, period), use the **latest such filing**. Consequences:
- An annual report filed after the cutoff is invisible, even if its fiscal year ended before.
- An amendment, or a restated comparative, is used **only once it was public**.
- Earlier differing values are listed as **revisions**.
- Two filings on the same date that disagree become an **unresolved conflict**,
  and no value is chosen.

For the Phase 3 metrics, only **full-year** flows are used (350–380 days).
Quarterly and year-to-date flows are kept in the data but filtered out.

## 6. What Company Facts cannot provide (manual entry required)

| Item | Why it's missing | Where to enter it |
|---|---|---|
| Individual debt instruments, rates, collateral | Tagged with dimensions, which Company Facts excludes | (future) instrument CSV |
| Credit facilities (commitment, drawn, letters of credit) | Dimensional, or text in the debt note | `data/manual/credit_facilities.csv` |
| A maturity table that isn't tagged, or is tagged only partly | Custom tags or dimensions | `data/manual/debt_maturities.csv` |
| A line that doesn't exist (e.g. no short-term borrowings) | No tag ≠ zero | `data/manual/manual_facts.csv`, as a reported 0 with the reason |
| Capex split across custom airline tags | Custom extension tags aren't in Company Facts | `data/manual/manual_facts.csv` |

Manual entries use the same models and validation. They must include the
`accession_number`, the `filing_date` of the document read, and a `notes`
reason.

## 7. Manual verification workflow

1. Run `scripts/sec_report.py --company X --period-end YYYY-12-31 --cutoff YYYY-MM-DD`.
   Section 4 lists every **material** figure still unverified, with its filing link.
2. Open the link, find the figure in the 10-K (the balance sheet, the cash flow
   statement, or the debt note's maturity table).
3. Add a row to `data/verification/verification_log.csv`:
   - `verified`: the value matches
   - `corrected`: give `verified_value` and `reason`
   - `rejected`: give `reason`. The value is excluded from analysis
   - Always give `document_location` (e.g. "10-K p.84, Note 7"), `verified_by` and `verified_on`
4. Re-run the report. The item's status changes and the reason appears in its notes.

Safety rules: a decision applies only if company, item, period, accession
**and the extracted value** all match. A stale entry is reported, not applied.
Corrections are re-validated.

**Material figures:** cash and equivalents, short-term borrowings, current and
long-term debt, lease liabilities, operating income, D&A, interest expense,
operating cash flow, capex, and every debt maturity bucket.

## 8. Known limitations

- Company Facts reflects the SEC's processing of the XBRL, so the HTML filing is the authority. That's why there's verification.
- Custom extension tags and dimensional facts aren't captured.
- Interest expense may be reported net of capitalized interest. Check this during verification.
- Lease *maturity tables* aren't extracted yet (only lease liabilities).
- No LTM (last-twelve-months) construction yet. That's planned for the backtest (Phase 9).
