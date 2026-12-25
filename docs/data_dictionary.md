# Data dictionary

This document describes what is **implemented** as of Phase 4. Sections 1–6
cover financial-statement facts (Phase 1). Section 7 covers debt, lease and
credit-facility records (Phase 2). Sections 8–11 cover provenance, the company
registry, verification and manual entry (Phase 4). The code source
of truth is `src/debtwall/models/financial_fact.py` (`METRIC_DEFINITIONS`).

## 1. Record structure: one row = one fact (long format)

| Field | Type | Required | Meaning |
|---|---|---|---|
| `company_id` | text | yes | Short internal identifier (later: SEC CIK and ticker) |
| `company_name` | text | yes | Display name |
| `metric` | enumerated text | yes | One of the metrics in section 3 |
| `period_start` | date (YYYY-MM-DD) | flows only | First day of the period. **Blank** for balance sheet items |
| `period_end` | date | yes | Last day of the period, or the balance sheet date |
| `value` | decimal | if reported | The number **as reported**, at its reported scale. No thousands separators |
| `scale` | `units` / `thousands` / `millions` / `billions` | yes | The scale the source reported in |
| `currency` | 3-letter code | yes | ISO-style code, e.g. `USD` |
| `status` | `reported` / `not_disclosed` / `missing` | yes | Why a value is or isn't present (section 2) |
| `filing_date` | date | yes | When the figure became publicly available. Must be on or after `period_end` |
| `source` | text | yes | Where the figure came from |
| `notes` | text | no | Explanation of anything unusual |

**Why long format?** Each number carries its own period, scale, currency, status
and source, so none of them can be lost or mismatched. SEC data arrives in this
shape too.

## 2. Value status: zero vs missing

| Status | `value` | Meaning | Example |
|---|---|---|---|
| `reported` | required (may be `0`) | The source states this number | Alpha Air short-term borrowings = **0** |
| `not_disclosed` | blank | The source doesn't disclose this item | A company that doesn't separate restricted cash |
| `missing` | blank | It should exist, but we don't have it | Beta Air capex (deliberately missing in the sample) |

A blank value is **never** converted to zero. Treating a missing debt figure as
zero would make a company look debt-free.

## 3. Metrics

**Sign convention:** costs and outflows are stored as **positive magnitudes**.
For example, capex of 1,000 is stored as `1000`, not `-1000`. Only metrics marked
"Can be negative" accept negative values. A negative value anywhere else is
rejected as a data error.

**Instant vs duration:** balance sheet items are **instant** (a snapshot on
`period_end`). Income statement and cash flow items are **duration** (a total
accumulated between `period_start` and `period_end`).

### Income statement (duration)

| Metric | Definition | Can be negative | Notes |
|---|---|---|---|
| `revenue` | Total operating revenue earned in the period | no | |
| `total_operating_expenses` | All operating costs, **including** D&A | no | |
| `depreciation_and_amortization` | Non-cash allocation of long-lived asset cost to the period | no | Added back to get from profit to cash flow |
| `operating_income` | Revenue − operating expenses. **Used as EBIT in this project** | yes | A loss gives negative EBIT |
| `interest_expense` | **Gross** interest cost on borrowings | no | Gross, not net of interest income. This choice must stay consistent (CLAUDE.md §5) |
| `net_income` | Profit after interest and tax | yes | |

### Balance sheet (instant)

| Metric | Definition | Can be negative | Notes |
|---|---|---|---|
| `cash_and_cash_equivalents` | Unrestricted cash and highly liquid short-term investments | no | Starting point for "eligible cash" |
| `restricted_cash` | Cash held but not freely usable (collateral, deposits) | no | **Excluded** from eligible cash in later phases |
| `total_current_assets` | Assets expected to become cash within 12 months | no | |
| `total_assets` | Everything the company owns | no | |
| `short_term_borrowings` | Borrowings due within 12 months by origin (e.g. a drawn credit line) | no | Part of total borrowings |
| `current_portion_long_term_debt` | Principal of long-term debt due within 12 months | no | **Principal, not interest.** The near-term part of the debt wall |
| `long_term_debt` | Principal of long-term debt due after 12 months | no | Excludes the current portion |
| `current_lease_liabilities` | Lease obligations due within 12 months, operating + finance | no | **Not** part of borrowings |
| `noncurrent_lease_liabilities` | Lease obligations due after 12 months, operating + finance | no | **Not** part of borrowings |
| `total_current_liabilities` | Obligations due within 12 months | no | |
| `total_liabilities` | Everything the company owes | no | |
| `total_equity` | Assets − liabilities | yes | Negative equity (a "deficit") does occur in practice |

### Cash flow statement (duration)

| Metric | Definition | Can be negative | Notes |
|---|---|---|---|
| `operating_cash_flow` | Net cash generated by operating activities | yes | Under US GAAP this includes interest paid |
| `capital_expenditure` | Cash paid for property and equipment, e.g. aircraft | no | Positive magnitude |

## 4. Derived quantities (definitions only; calculated from Phase 3)

These are **not stored**. They will be calculated, tested and documented in
`docs/methodology.md`:

- Total borrowings = short-term borrowings + current portion of long-term debt + long-term debt
- Lease liabilities = current + non-current lease liabilities (shown separately)
- EBITDA = operating income + D&A
- Free cash flow (simplified) = operating cash flow − capital expenditure

## 5. Normalization

All analysis uses **USD millions**: `value × scale multiplier ÷ 1,000,000`.
The original value and scale are kept alongside the result, with a text record
of the conversion. Non-USD facts are valid records but are **refused** by
normalization, because there's no exchange-rate methodology yet.

## 6. Sample dataset

`data/sample/fictional_airlines_fy2025.csv` contains 40 facts: 20 metrics for
each of two **fictional** airlines, fiscal year 2025.

| | Alpha Air | Beta Air |
|---|---|---|
| Reported scale | millions | thousands |
| Profile | Profitable, moderate near-term maturities | Operating loss, large near-term maturities |
| Special cases | Short-term borrowings reported as **0** | Negative EBIT and net income. Capex **missing** |
| Balance check | 17,000 = 14,000 + 3,000 | 6,000 = 5,400 + 600 (USD m) |

## 7. Debt, lease and credit-facility records (Phase 2)

Code: `src/debtwall/models/debt.py`. Sample files: `data/sample/*_fy2025.csv`.

### 7.1 Shared provenance fields (every record)

| Field | Meaning |
|---|---|
| `company_id` | Company identifier |
| `as_of_date` | The **balance sheet date** the record describes |
| `scale`, `currency` | Apply to **every amount** in the record |
| `filing_date` | When the information became public. Must be on or after `as_of_date` |
| `source`, `notes` | Origin and explanations |

### 7.2 Maturity buckets

`year_1` … `year_5`, `thereafter`. Year N is the interval
(as_of + N−1 years, as_of + N years]. For a 31 Dec 2025 balance sheet,
`year_1` = calendar 2026. Exactly one year after the balance sheet date still
counts as year 1. A 29 February anniversary falls back to 28 February.

### 7.3 `DebtMaturityEntry`: the 10-K maturity table

| Field | Meaning |
|---|---|
| `bucket` | Maturity bucket |
| `principal` | **Face** amount of principal due in that bucket (not carrying amount, not interest) |
| `status` | `reported` / `not_disclosed` / `missing`, as in section 2 |

Covers **long-term debt only**. Short-term borrowings (e.g. a drawn revolver)
are not in this table.

### 7.4 `DebtInstrument`: one loan, bond or note

| Field | Values / meaning |
|---|---|
| `instrument_id`, `name` | Identifier and description |
| `instrument_type` | `term_loan`, `bond`, `equipment_note`, `convertible_note`, `other` |
| `security` | `secured`, `unsecured`, `unknown` |
| `rate_type` | `fixed`, `floating`, `unknown` |
| `fixed_rate_percent` | **Percent**: `4.5` = 4.5% a year. Required for fixed, forbidden for floating |
| `benchmark`, `margin_percent` | e.g. `SOFR` + `2.25`. Required for floating, forbidden for fixed |
| `repayment_type` | `bullet`, `amortizing`, `unknown` |
| `maturity_date` | Final repayment date. Must be after `as_of_date` |
| `principal_outstanding` | Face amount outstanding. Must be > 0 |
| `repayment_year_1` … `repayment_thereafter` | Principal repaid in each bucket. Each ≥ 0 |

Validation rules:
- the repayments sum exactly to `principal_outstanding`
- the last non-zero bucket is the bucket containing `maturity_date`
- a bullet instrument repays in exactly one bucket
- `unknown` terms are allowed with no rate, so terms are never guessed

### 7.5 `LeaseMaturityEntry` and `LeaseLiabilitySummary`

| Record | Fields | Meaning |
|---|---|---|
| `LeaseMaturityEntry` | `lease_type` (`operating`/`finance`), `bucket`, `undiscounted_payment`, `status` | Actual future cash payments (not present value) |
| `LeaseLiabilitySummary` | `lease_type`, `imputed_interest`, `present_value` | Σ undiscounted − imputed interest = present value = balance sheet liability |

Undiscounted payments and present values are **different quantities** and are
never added together.

### 7.6 `CreditFacility`: revolving credit line

| Field | Meaning |
|---|---|
| `facility_id`, `name` | Identifier |
| `committed` | `true` if the bank is contractually obliged to lend (subject to conditions) |
| `security` | `secured` / `unsecured` / `unknown` |
| `commitment` | Maximum the bank will lend. Must be > 0 |
| `drawn` | Amount currently borrowed under the facility |
| `letters_of_credit` | Letters of credit issued under the facility (they use up capacity) |
| `maturity_date` | Facility expiry. Must be after `as_of_date` |

Rule: `drawn + letters_of_credit ≤ commitment`. Available capacity
(commitment − drawn − letters of credit) is **calculated in Phase 3**, not stored.

### 7.7 Reconciliation checks (`src/debtwall/quality/debt_checks.py`)

| Check | Compares | Default tolerance | Why that tolerance |
|---|---|---|---|
| `maturities_vs_balance_sheet` | Σ maturity table (face) vs current portion + long-term debt (carrying) | 3% relative | Face exceeds carrying by unamortized discounts and issuance costs. 3% is a project review trigger, not an accounting rule |
| `year_one_vs_current_portion` | Year-1 maturities vs current portion of LTD | 3% relative | Same reason |
| `instruments_roll_up` | Σ instrument repayments per bucket vs maturity table | 1 USD m | Should match except for rounding |
| `lease_present_values` | Σ undiscounted − imputed interest vs present value, per lease type | 1 USD m | Arithmetic identity |
| `lease_liabilities_vs_balance_sheet` | Σ present values vs current + non-current lease liabilities | 1 USD m | Should match except for rounding |

Every check returns **not assessed** when inputs are missing or duplicated.

### 7.8 Phase 2 sample (fictional, USD millions after conversion)

| | Alpha Air | Beta Air |
|---|---|---|
| Maturities Y1–Y5, thereafter | 800, 1,100, 900, 1,200, 1,000, 2,600 | **1,200**, 300, 600, 200, 400, 350 |
| Face vs carrying | 7,600 vs 7,500 | 3,050 vs 3,000 |
| Instruments | 6 (20% floating, 64% secured) | 4 (62% floating, 92% secured) |
| Revolver | 1,500 committed, undrawn, expires 2028 | 300 committed, 100 drawn, 150 letters of credit, **expires 2026** |
| Lease liabilities | 2,100 (operating 1,700, finance 400) | 1,020 (operating 820, finance 200) |

## 8. Provenance fields (Phase 4)

Code: `src/debtwall/models/provenance.py`. Every `FinancialFact` and every
debt record (section 7) carries these **optional** fields. Manually entered
sample files may omit the columns, and the defaults apply.

| Field | Meaning | Default |
|---|---|---|
| `cik` | SEC Central Index Key, 10 digits zero-padded | blank |
| `xbrl_tag` | US GAAP tag the value came from (`A+B` when components were summed) | blank |
| `accession_number` | EDGAR filing ID, e.g. `0001498710-23-000012` (format validated) | blank |
| `form_type` | `10-K`, `10-K/A`, `10-Q`, `10-Q/A` | blank |
| `source_url` | Filing index page, for human verification | blank |
| `extraction_method` | `manual_entry` or `sec_company_facts` | `manual_entry` |
| `validation_status` | `unverified`, `verified`, `corrected` or `rejected` | `unverified` |

SEC-extracted facts use `scale = units` (whole dollars) and
`source = "SEC EDGAR Company Facts API"`. `notes` records the filing's
`fy`/`fp` labels for reference only.

## 9. Company registry (`data/reference/airlines.csv`)

| Field | Meaning |
|---|---|
| `company_id` | Internal ID used everywhere (e.g. `SPIRIT`) |
| `name` | Legal name |
| `cik` | 10-digit CIK: the permanent key |
| `ticker` | Display label only. May change or disappear |
| `fiscal_year_end` | `MM-DD` |
| `role` | e.g. `case_study`, `comparator` |
| `cik_verification` | `unverified` / `verified`. Ingestion requires `verified` |
| `verified_on` | Required when verified |
| `notes` | Free text |

## 10. Verification log (`data/verification/verification_log.csv`)

| Field | Meaning |
|---|---|
| `company_id`, `record_type` (`financial_fact` / `debt_maturity`) | What was checked |
| `item` | A metric name, or a maturity bucket |
| `period_end` | Period end, or balance sheet date |
| `accession_number` | The filing the extracted value came from |
| `scale`, `extracted_value` | The value as extracted (must match the record exactly) |
| `verified_value` | The value in the document. Required for `corrected` |
| `outcome` | `verified` / `corrected` / `rejected` |
| `document_location` | Where it was checked, e.g. `10-K p.84, Note 7` |
| `verified_by`, `verified_on` | Who and when |
| `reason` | Required for `corrected` and `rejected` |

## 11. Manual entry files (`data/manual/`)

| File | Model | Use for |
|---|---|---|
| `manual_facts.csv` | `FinancialFact` | Lines Company Facts lacks: a reported zero, custom-tagged capex |
| `debt_maturities.csv` | `DebtMaturityEntry` | Maturity tables that aren't (fully) tagged |
| `credit_facilities.csv` | `CreditFacility` | Revolvers, from the 10-K debt note |

Manual rows must carry the filing's `accession_number` and `filing_date`,
and a `notes` reason. They go through the same point-in-time selection.
