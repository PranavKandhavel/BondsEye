# Backtest findings: Spirit Airlines, information cutoff 31 December 2023

> **Status: NOT YET RUN on real data.** The backtest machinery is built and
> tested (`src/debtwall/backtest/`, `tests/unit/test_backtest.py`,
> `tests/integration/test_end_to_end.py`), but no Spirit data has been
> retrieved. `.env` has no `SEC_USER_AGENT` or `FRED_API_KEY`, and the debt
> maturity table and credit facilities still have to be entered by hand from
> the filings. **No result below may be quoted until this status changes.**

## 1. Design (fixed before any result is seen)

| Item | Value | Where |
|---|---|---|
| Company | Spirit Airlines Inc. (CIK to be verified with `scripts/verify_companies.py`) | `data/reference/airlines.csv` |
| Information cutoff | 2023-12-31 | `config/backtests/spirit_2023.toml` |
| Period assessed | Fiscal year ending 2022-12-31: the latest **annual** statements public at the cutoff | same |
| Horizon | 1 year after the balance sheet date | same |
| Benchmarks | FRED `DGS5` and `SOFR`, fetched **as published on 2023-12-31** (vintage) | `scripts/run_backtest.py` |
| Scenarios and thresholds | The defaults in `config/`, set in Phases 5 and 7 **without** looking at the outcome | config SHA-256 hashes recorded in the manifest |
| Outcome | Chapter 11 filing, recorded separately and **unverified** until cited | `config/backtests/spirit_2023_outcome.toml` |

**A data-recency limitation is built into the design.** At 31 Dec 2023 the
FY2023 10-K didn't exist yet (it was filed in 2024). The Q1–Q3 2023 10-Qs did
exist, but the model only uses annual figures (no LTM). So the assessment
looks at a balance sheet that's 12 months old at the cutoff. Anything that got
worse during 2023 is invisible unless LTM is added (see section 5).

## 2. How to complete the run

1. Create `.env` from `.env.example` and set `SEC_USER_AGENT` (your app name
   and contact email) and `FRED_API_KEY`.
2. `python scripts/verify_companies.py`, then set Spirit's `cik_verification`
   to `verified` in `data/reference/airlines.csv`.
3. `python scripts/ingest_sec.py --company SPIRIT`, then read the issues file
   in `data/processed/sec/`.
4. From the **FY2022 10-K (filed early 2023)**, enter by hand:
   - debt maturity buckets missing from Company Facts → `data/manual/debt_maturities.csv`
   - committed credit facilities (commitment, drawn, letters of credit, expiry)
     → `data/manual/credit_facilities.csv`
   - any missing core facts (e.g. short-term borrowings) → `data/manual/manual_facts.csv`

   Each row needs its accession number, filing date and source URL. Use only
   documents filed on or before 2023-12-31.
5. Verify every material figure in `data/verification/verification_log.csv`
   (location in the document, the value you checked, the outcome).
6. `python scripts/run_backtest.py`. **Review the result and write sections 3–4
   before** running `python scripts/run_backtest.py --compare-outcome`.
7. Copy the manifest fingerprint into section 3.

An offline rehearsal (`--illustrative 3.84 5.38`) produces a run marked
**INVALID**. It must never be reported as a finding.

## 3. What the model knew and what it flagged (to complete)

- Manifest: `data/backtests/spirit_2023/manifest.json`. Fingerprint: _pending_.
- Filings used (form, accession, filing date): _pending_.
- Benchmarks (value, observation date, vintage): _pending_.
- Screening label and drivers (copy the summary sentence): _pending_.
- Items still unverified or entered by hand: _pending_.

## 4. Sensitivity (to complete)

| Check | Label | Flags |
|---|---|---|
| Thresholds ×0.8 / ×1.0 / ×1.2 strictness | _pending_ | |
| Cash buffer 0 / 500 / 1,000 USD m | _pending_ | |
| Base spread 300 / 450 / 750 / 1,200 bps | _pending_ | |

Conclusion to write: is the label stable, or does it depend on one assumption?

## 5. Outcome comparison (complete only after sections 3–4)

The five questions from CLAUDE.md section 7:
1. **What did the model know at the cutoff?** _pending_
2. **What warning indicators did it identify?** _pending_
3. **What did it fail to identify?** Use the factor checklist printed by
   `--compare-outcome`. Research each "not captured" factor from sources dated
   **on or before** the cutoff, and cite them.
4. **Which assumptions affected the outcome?** _pending (from section 4)_
5. **Did the result depend on hindsight?** Checks:
   - every input filed on or before the cutoff (guarded in code; listed in the manifest)
   - benchmarks fetched as a vintage
   - thresholds and spreads set before the run (config hashes)
   - no threshold changed after seeing the result (if one was, disclose it here)

## 6. What this backtest can and cannot show

- **It can show** whether warning indicators were visible in public data at
  the cutoff, and which ones.
- **It cannot show** that the model predicts bankruptcy. It's one case with no
  base rate: we don't know how many airlines the same rules flag that did
  *not* fail (false positives). A real validation needs many companies over
  many years.
- **A missed warning** is a result too. It points to factors outside the rules
  (operations, strategy, recent cash burn, covenants, market access).
