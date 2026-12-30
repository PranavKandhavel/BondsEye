# Backtest findings: Spirit Airlines, information cutoff 31 December 2023

> **Status: RUN on real data on 2026-12-30 (sections 3–4 written before the
> outcome comparison).** Every input is still `unverified`: the figures were
> cross-checked against the 10-K text by the assistant, but no person has yet
> confirmed them in `data/verification/verification_log.csv`. Treat the
> result as provisional until that is done (see section 7).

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

## 3. What the model knew and what it flagged

- Manifest: `data/backtests/spirit_2023/manifest.json`. Fingerprint:
  `d73eebc4daaa698b83a189b4612a37b8ad2370adfaf77a69b0c0da2b2db7edb8`
  (code `7d3b51f`-dirty: run before the fixes below were committed; re-run
  after committing to get a clean code version).
- CIK 0001498710 confirmed via the SEC submissions API on 2026-12-30. It filed
  as "Spirit Airlines, Inc." until 2025-03-13, then was renamed "Spirit Aviation
  Holdings, Inc." (same CIK).

**Filings used** (all filed before the 2023-12-31 cutoff):

| Form | Accession | Filed | Used for |
|---|---|---|---|
| 10-K FY2022 | 0001498710-23-000080 | 2023-02-06 | Income statement, cash flow, interest expense, maturity table, revolver, restricted cash, capex |
| 10-Q Q3 2023 | 0001498710-23-000191 | 2023-10-26 | 2022-12-31 balance sheet (comparative column: the latest filing reporting it). Values identical to the 10-K |

The FY2023 10-K (filed 2024-02-09) was correctly excluded.

**Inputs (USD millions, FY2022 / at 2022-12-31):**

| Item | Value | Source | Method |
|---|---|---|---|
| Revenue | 5,068.4 | 10-K | Company Facts |
| Operating income (EBIT) | −598.9 | 10-K | Company Facts |
| D&A | 313.1 | 10-K | Company Facts |
| Interest expense (gross, before capitalised interest) | 139.9 | 10-K | Company Facts (`InterestExpenseDebt`) |
| Operating cash flow | −89.0 | 10-K | Company Facts |
| Capex (purchase of property and equipment) | 237.6 | 10-K cash flow statement | Manual. Excludes PDPs (8.5) and capitalised interest (18.2) |
| Cash and cash equivalents | 1,346.4 | 10-Q comparative | Company Facts |
| Restricted cash (excluded from eligible cash) | 119.4 | 10-K balance sheet | Manual |
| Short-term borrowings | 0 (reported) | 10-K balance sheet / Note 12 | Manual. No such line; revolver undrawn |
| Current portion of LTD | 346.4 | 10-Q comparative | Company Facts |
| Long-term debt, non-current | 3,200.2 | 10-Q comparative | Company Facts |
| Operating lease liabilities (current + non-current) | 188.3 + 2,455.6 | 10-Q comparative | Company Facts |
| Revolving credit facility | 300.0 committed, undrawn, matures 2024-03-30 | 10-K Note 12 | Manual |
| Maturities 2023 / 24 / 25 / 26 / 27 / after | 336.6 / 222.1 / 1,324.0 / 731.1 / 197.3 / 831.3 | 10-K Note 12 | Company Facts (fully tagged) |

**Reconciliation:** the maturity buckets sum to 3,642.4, exactly the "Long-term
debt" principal in Note 12. Less the 95.8 unamortised discount = 3,546.6 =
346.4 current + 3,200.2 non-current carrying value. Open point: current
portion (346.4) vs year-1 maturities (336.6) differ by 9.8. Not yet explained.

**Benchmarks** (FRED, vintage 2023-12-31): DGS5 3.83% and SOFR 5.40%, both
observed 2023-12-28. The 12-29 prints were not yet published on 12-31, so the
strict point-in-time rule excludes them.

**Screening label: ✕ At risk.** Relationship view: Monitor.

| Dimension | Label | Driver |
|---|---|---|
| Liquidity vs maturities | Safe | Available liquidity 1,646 (cash 1,346 + undrawn revolver 300) covers the 337 due within 12 months 4.89x (cash alone 4.0x) |
| Stressed interest coverage | **At risk** | EBIT −599: earnings cover no interest, before or after refinancing (coverage −4.28x) |
| Leverage | **At risk** | EBITDA −286: Debt/EBITDA not meaningful. Borrowings cannot be serviced from operating earnings |
| Maturity concentration | Watch | 36.3% of scheduled principal falls in one year (2025: 1,324) |
| Funding gap (adverse: 50% refinanced) | Safe | Liquidity left after repaying half the 2023 maturities: 1,478 |

Other metrics: free cash flow −326.6, net debt 2,200.3, borrowings 3,546.6,
lease-adjusted debt 6,190.5, current ratio 1.25x.

**Stress scenarios** (applied to the 336.6 maturing within 12 months):
incremental interest +8.0 optimistic (6.33%), +14.8 base (8.33%), +7.5
adverse (12.33%). Adverse is *lower* than base by design: only half is
refinanced, and the rest is repaid from cash. That moves the strain from
interest cost to liquidity (−168 of cash).

**Plain-language reading:** on information public at the end of 2023, the
screen said **no near-term cash crunch, but a business that wasn't earning its
interest**. FY2022 operating loss of ~$600m, negative operating cash flow and
FCF, plus a large 2025 maturity cluster. The liquidity flag was clean only
because the 2023 maturities were small next to the cash balance.

## 4. Sensitivity

| Check | Label | Flags |
|---|---|---|
| Thresholds ×0.8 / ×1.0 / ×1.2 strictness | At risk / At risk / At risk | ×0.8: coverage, leverage. ×1.0 and ×1.2: + concentration |
| Cash buffer 0 / 500 / 1,000 USD m | At risk (all) | coverage, leverage, concentration |
| Base spread 300 / 450 / 750 / 1,200 bps | At risk (all) | coverage, leverage, concentration |

**Conclusion:** the label is **stable**. It doesn't depend on the spread, the
cash buffer or the threshold strictness. That's because it's driven by
*negative* EBIT and EBITDA, which fail any positive coverage threshold. The
concentration flag is the one result that moves (it drops out under looser
thresholds). Spread assumptions change the size of the interest increase, not
the label, because coverage is already negative before any stress.

**Design caveat:** the assessment uses FY2022 annual figures, 12 months old at
the cutoff. The Q1–Q3 2023 10-Qs were public but unused (no LTM support).

## 5. Outcome comparison (written after sections 3–4)

**Outcome:** Chapter 11 petition filed **2024-11-18**, 323 days after the
cutoff. Source: Spirit 8-K filed 2024-11-18, Item 1.03, accession
0000950103-24-016405 (`config/backtests/spirit_2023_outcome.toml`; still marked
`unverified` until you confirm it).

1. **What did the model know at the cutoff?** FY2022 annual statements and the
   FY2022 maturity table (10-K filed 2023-02-06), the 2022-12-31 balance sheet,
   the undrawn $300m revolver, and DGS5/SOFR as published on 2023-12-31.
   Nothing filed after the cutoff (section 3).

2. **What warning indicators did it identify?** An **At risk** label driven by
   (a) negative EBIT, so interest isn't covered even before refinancing stress,
   and (b) negative EBITDA, so borrowings can't be serviced from operating
   earnings. Plus a Watch-level maturity concentration in 2025 (36% of
   principal, 1,324: mainly the 8.00% secured notes due 2025).

3. **What did it fail to identify?** Its liquidity dimension said **Safe**
   (4.9x). That was true at 2022-12-31 but 12 months stale at the cutoff.
   The Q3 2023 10-Q (0001498710-23-000191, filed 2023-10-26, **before** the
   cutoff) already showed what the model could not see:

   | Factor (checklist status) | Pre-cutoff evidence in the Q3 2023 10-Q |
   |---|---|
   | Recent cash burn (not captured) | Liquidity fell from **$1,753.5m** (2022-12-31, per the FY2022 10-K) to **$1,229.3m** at 2023-09-30. 9M 2023 operating loss **$280.9m** (Q3 alone −$188.8m). 9M operating cash flow −$63.9m |
   | Rising financing cost (captured only via assumptions) | 9M 2023 interest expense **$121.9m** vs $91.7m in 9M 2022 |
   | Operating disruption (not captured) | Pratt & Whitney GTF powder-metal recall (RTX announcement 2023-07-25). Spirit says all GTF engines in its fleet may need removal and inspection, mainly in 2023–24 but through 2026 |
   | Strategic event (not captured) | JetBlue merger pending. Regulatory approvals not obtained; outside date auto-extended to **2024-01-28** |
   | Future funding need (not captured) | No financing commitments for **94** of its firm Airbus aircraft orders (deliveries through 2029) |
   | Covenants (not captured) | Revolver requires ≥ $400m liquidity while drawn. Card processors may impose holdbacks if liquidity covenants are breached (10-K Note 12; 10-Q) |
   | Leases (partly captured) | $2.6bn of operating lease liabilities shown but excluded from the leverage rule |

   An LTM (last-twelve-months) extension using the 10-Qs would have refreshed
   the earnings and liquidity inputs. It's the most valuable next improvement.

4. **Which assumptions affected the outcome?** For this case, almost none
   changed the label (section 4): it held across spreads 300–1,200 bps,
   buffers 0–1,000 and thresholds ×0.8–×1.2. What mattered was the
   **data-recency design** (annual only) and the use of **unrestricted cash**
   in the liquidity test: both made liquidity look comfortable.

5. **Did the result depend on hindsight?** No, as far as these checks reach:
   - every input filed on or before the cutoff (guarded in code, listed in the
     manifest). The FY2023 10-K (filed 2024-02-09) was excluded
   - benchmarks fetched as a vintage (realtime 2023-12-31). The 12-29 print was
     excluded because it was not yet published
   - thresholds and spreads unchanged since Phases 5 and 7 (config hashes in
     the manifest). Nothing was tuned after seeing the outcome
   - **Disclosure:** two code bugs were fixed during this run (section 7).
     Neither touched thresholds or formulas. Both concern data access, and the
     interest-expense fix *added* data that was public at the cutoff.
   - **Disclosure:** the person running the test knew the outcome. Manual
     choices (capex definition, short-term borrowings = 0) follow the
     documented definitions and are recorded with their reasons.

**Bottom line:** the screen **did** raise a warning on public information,
323 days before the filing, but for *profitability* reasons. It rated
near-term *liquidity* Safe on year-old data. That's evidence that the
earnings indicators were visible, **not** evidence that the model predicts
bankruptcy (one case, no false-positive base rate).

## 7. Run log and open items (2026-12-30)

Code fixes made during this run (tests added; 358 pass):
1. **FRED client:** with httpx ≥ 0.28, `get(url, params=...)` replaced the
   URL's query string, so FRED only ever received the API key (HTTP 400).
   Fixed by merging the key into the URL. Regression test added.
2. **Company Facts tag ranking (look-ahead bug):** tags were ranked per period
   *across all filings*. A 2025 10-K re-tagging FY2022 interest as
   `InterestExpenseNonoperating` erased the FY2022 10-K's `InterestExpenseDebt`
   value, so the 2023 cutoff saw no interest expense. Now ranked per period
   **and filing**. Regression test added.
3. `run_backtest.py` forces UTF-8 output (the Windows console crashed on ✕).

Open items for the student:
- [ ] Verify the material figures in section 3 against the 10-K and record
      each one in `data/verification/verification_log.csv` (with
      `verified_by` = you). Priority: the maturity table, cash, restricted
      cash, interest expense, EBIT, the revolver.
- [ ] Confirm the outcome 8-K and set `validation_status = "verified"`.
- [ ] Explain the 9.8 gap between the current portion of LTD (346.4) and
      year-1 maturities (336.6).
- [ ] Commit, then re-run `python scripts/run_backtest.py` so the manifest
      records a clean code version.

## 6. What this backtest can and cannot show

- **It can show** whether warning indicators were visible in public data at
  the cutoff, and which ones.
- **It cannot show** that the model predicts bankruptcy. It's one case with no
  base rate: we don't know how many airlines the same rules flag that did
  *not* fail (false positives). A real validation needs many companies over
  many years.
- **A missed warning** is a result too. It points to factors outside the rules
  (operations, strategy, recent cash burn, covenants, market access).
