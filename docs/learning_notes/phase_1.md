# Phase 1: Accounting and financial statement foundations

> A draft for you to rewrite in your own words.

## 1. Three statements, three questions

| Statement | Question | Time dimension |
|---|---|---|
| Income statement | Did it earn a profit over the period? | Duration (flow) |
| Balance sheet | What does it own and owe at one moment? | Instant (stock) |
| Cash flow statement | Where did cash actually come from and go? | Duration (flow) |

**Stock vs flow:** "revenue for 2025" is a flow over a year. "Cash at
31 Dec 2025" is a snapshot. Our data model enforces this: balance sheet facts
have only `period_end`, and flows need both `period_start` and `period_end`.

## 2. Alpha Air (fictional), FY2025, USD millions

### Income statement
| | |
|---|---|
| Revenue | 10,000 |
| Operating expenses (incl. D&A 700) | (9,100) |
| **EBIT (operating income)** | **900** |
| Interest expense | (300) |
| Income tax | (150) |
| **Net income** | **450** |

EBITDA = 900 + 700 = **1,600**.

### Balance sheet at 31 Dec 2025
| Assets | | Liabilities & equity | |
|---|---|---|---|
| Cash & equivalents | 1,300 | Accounts payable | 1,000 |
| Restricted cash | 200 | Air traffic liability | 1,800 |
| Receivables | 550 | Current portion of LTD | 800 |
| Other current | 450 | Current lease liabilities | 300 |
| | | Other current | 400 |
| **Current assets** | **2,500** | **Current liabilities** | **4,300** |
| Aircraft & equipment | 12,000 | Long-term debt | 6,700 |
| Lease right-of-use assets | 2,000 | Non-current leases | 1,800 |
| Other | 500 | Other non-current | 1,200 |
| | | **Equity** | **3,000** |
| **Total** | **17,000** | **Total** | **17,000** |

### Cash flow statement
| | |
|---|---|
| Net income | 450 |
| + D&A | 700 |
| + Increase in air traffic liability | 100 |
| − Increase in receivables | (50) |
| **Operating cash flow** | **1,200** |
| Capex | (1,000) |
| New borrowing | 500 |
| Debt principal repaid | (600) |
| **Net change in cash** | **+100** (1,400 → 1,500 incl. restricted) |

Free cash flow (simplified) = 1,200 − 1,000 = **200**.

## 3. Four earnings numbers for the same company and year

| Measure | Alpha Air | What it includes / excludes |
|---|---|---|
| Net income | 450 | After interest and tax. Includes non-cash D&A |
| EBIT | 900 | Before interest and tax |
| EBITDA | 1,600 | Also before D&A. **Ignores the cost of aircraft** |
| Operating cash flow | 1,200 | Actual cash from operations. Includes working-capital timing |
| Free cash flow | 200 | OCF after paying for aircraft |

For an airline, EBITDA (1,600) vs FCF (200) shows why EBITDA flatters
capital-intensive businesses.

## 4. How the statements connect

| Link | Numbers |
|---|---|
| Net income → equity | 2,550 + 450 = 3,000 |
| Net income → OCF starting line | 450 |
| Capex and D&A → aircraft | 11,700 + 1,000 − 700 = 12,000 |
| CFS ending cash → balance sheet | 1,500 = 1,300 + 200 restricted |
| Financing → debt | 7,600 + 500 − 600 = 7,500 |

## 5. Key distinctions

- **Principal vs interest.** Principal repaid (600) is in the *financing* section
  only. Interest (300) is an *expense* on the income statement.
- **Current vs non-current.** Current means within 12 months. The current portion
  of LTD (800) is principal due within 12 months.
- **Restricted cash.** It's on the balance sheet but not freely usable, so it's
  excluded from eligible cash.
- **Borrowings vs leases.** Borrowings = 0 + 800 + 6,700 = 7,500. Leases =
  2,100, shown separately.
- **Air traffic liability.** Tickets paid but not yet flown. It's why airline
  working capital is often negative (2,500 − 4,300 = −1,800) without meaning
  distress.

## 6. What was built

| Component | File | Responsibility |
|---|---|---|
| Data model | `src/debtwall/models/financial_fact.py` | Validates one fact: period shape, sign, status, filing date, currency format |
| Normalization | `src/debtwall/normalization/units.py` | Converts to USD millions and keeps the original value |
| Loader | `src/debtwall/ingestion/csv_loader.py` | Reads the CSV and reports *all* invalid rows with line numbers |
| Quality checks | `src/debtwall/quality/checks.py` | Balance-sheet identity, duplicates, unreported values. Flags, never fixes |
| Sample data | `data/sample/fictional_airlines_fy2025.csv` | 40 facts, two fictional airlines |
| Script | `scripts/validate_sample.py` | Runs the pipeline and prints results |

Design choices:
- **Decimal, not float:** `0.1 + 0.2` as floats isn't exactly `0.3`.
- **Long format:** every value carries its own metadata.
- **Validity ≠ convertibility:** a EUR fact is valid, but normalization refuses it
  until an FX method exists.
- **Checks don't fix:** a correction must be a documented human decision.

## 7. Interview questions

**Q1. Why is operating cash flow different from net income?**
Net income includes non-cash expenses like D&A and records revenue when earned,
not when cash arrives. OCF adds back non-cash items and adjusts for
working-capital timing, such as customers prepaying tickets or receivables not
yet collected.

**Q2. Why is EBITDA misleading for airlines?**
It excludes depreciation, which represents the cost of aircraft, a real and
recurring need. Alpha Air's EBITDA is 1,600 but its free cash flow after buying
aircraft is only 200.

**Q3. Where does debt principal repayment appear, and why not on the income statement?**
In the financing section of the cash flow statement. Repaying principal reduces
a liability. It isn't a cost of running the business. Interest is the cost of
borrowing, so it's an expense.

**Q4. Why separate restricted cash?**
It's legally or contractually tied up, for example as collateral, so it can't be
used to repay maturing debt. Counting it would overstate liquidity.

**Q5. How does your system distinguish zero from missing?**
Every fact has a status: reported, not disclosed or missing. A reported zero
has the value 0. Missing facts have no value and are never converted to zero.
Quality checks return "not assessed" rather than "pass" when inputs are missing.

## 8. Gate

Without notes, trace how revenue, operating expenses, EBIT, interest, cash,
borrowings and cash flow relate to one another, using your own numbers.
