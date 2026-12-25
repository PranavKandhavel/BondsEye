# Phase 0: Finance foundations and project setup

> These notes are a starting draft. Rewrite them in your own words as you
> learn. That is part of passing the gate.

## 1. What banks and credit analysts do

A commercial bank earns money by lending. A credit analyst asks: **will this
borrower repay in full and on time?** They study how much is owed, when it is
due, and where the repayment cash will come from. Banks also look for
companies whose upcoming maturities create a **financing need**, which can be
a business opportunity. But a need to borrow is not the same as being a safe
borrower.

## 2. The four core debt words

| Word | Meaning | Illustrative example |
|---|---|---|
| Principal | Amount borrowed, repaid at the end | $1,000m bond |
| Interest | Periodic cost of borrowing | 5% × $1,000m = $50m per year |
| Maturity | Date the principal is due | Issued 2021, 5-year term, matures 2026 |
| Refinancing | Repaying old debt with new debt | Issue a new $1,000m bond in 2026 to repay the old one |

Key point: **paying interest does not reduce principal.** A company can make
every interest payment for 5 years and still owe the full $1,000m at maturity.

## 3. Debt wall

A debt wall is a concentration of maturities in a short period. Two airlines
with the **same total debt** can face very different risk depending on *when*
it is due:

| ($m, illustrative) | Year 1 | Years 2 to 10 | Total |
|---|---|---|---|
| Airline A | 300 | 2,700 (300/yr) | 3,000 |
| Airline B | 2,500 | 500 | 3,000 |

Airline B must refinance $2.5bn in one year. If markets are closed that year,
it is in trouble. Airline A needs only $300m.

## 4. Profitability vs liquidity vs solvency

- **Profitability:** Do earnings exceed costs over a period? (income statement)
- **Liquidity:** Is cash available *now* for obligations due *soon*? (cash, credit lines, near-term maturities)
- **Solvency:** Can assets and earnings support all debts in the long run? (leverage)

They can disagree. A company can be profitable but illiquid. That is the
central idea of this project.

## 5. Worked example: profitable but unable to repay

Fictional airline "SkyFict". **Illustrative numbers**, USD millions, one year.

| Item | Amount |
|---|---|
| Revenue | 5,000 |
| EBIT (operating income) | 400 |
| Interest expense | 150 |
| Cash available | 600 |
| Operating cash flow | 700 |
| Capital expenditure | 650 |
| Bond principal maturing next year | 1,500 |

1. **Profitable?** EBIT ÷ interest = 400 ÷ 150 ≈ 2.7x. Yes, profit covers interest.
2. **Free cash flow** = 700 − 650 = 50.
3. **Resources for repayment** ≈ 600 + 50 = 650.
4. **Shortfall** = 1,500 − 650 = **850**, which must be refinanced.
5. **Refinancing at higher rates:** old interest on the bond 1,500 × 4% = 60;
   new 1,500 × 9% = 135; increase = 75. Total interest goes 150 → 225, so
   coverage falls to 400 ÷ 225 ≈ 1.8x.
6. **If lenders refuse at any price**, SkyFict cannot pay the 1,500 and may
   default, while still reporting a profit.

Interest coverage tells you whether the company can pay the **rent** on its
debt. It says nothing about whether it can hand back the **whole loan**.

Real-world caveat: a company may also sell assets, draw on credit lines, cut
capex, or negotiate extensions. That is why this tool *screens* and never *predicts*.

## 6. Why airlines

- Capital-intensive: aircraft are expensive, so heavy debt and lease obligations.
- High fixed costs: small revenue drops can erase profit.
- Volatile costs: fuel and labour.
- Cyclical and shock-prone: recessions, pandemics, groundings, strikes.
- Thin margins in normal years.
- Aircraft leases: debt-like obligations reported separately from borrowings.
- Advance ticket sales bring cash in early. That helps liquidity, but it is an
  obligation to provide service, not free money.

## 7. Setup decisions (technical)

| Decision | Reason |
|---|---|
| Python 3.12, `requires-python >= 3.11` | Already installed and supported by all planned libraries. Differs from CLAUDE.md's suggested 3.11 only in the minor version. |
| `.venv` virtual environment | Isolates project packages, so setup is reproducible. |
| `src/` layout | Tests import the *installed* package, which catches packaging mistakes. |
| Minimal dependencies | Each library is added in the phase that first uses it. |
| Secrets in `.env` via pydantic-settings | No keys in code or Git. `SecretStr` hides the FRED key in logs. |
| Blank `.env` values become `None` | A blank `KEY=` must not look configured. Missing stays visibly missing. |

## 8. Interview questions

**Q1. Why can a profitable company fail to repay its debt?**
Profit is an accounting measure over a period. Repaying principal needs actual
cash on a specific date. If a large maturity exceeds available cash and the
company cannot refinance, it can default despite being profitable.

**Q2. What is the difference between principal and interest?**
Principal is the amount borrowed and repaid at maturity. Interest is the
periodic charge for borrowing it. Paying interest does not reduce principal.

**Q3. What is a debt wall and why does it matter?**
A concentration of maturities in a short period. It makes the company
dependent on credit market access at that moment: a closed market or a spike
in rates could cause a crisis.

**Q4. Why are airlines a good subject for refinancing-risk analysis?**
They are capital-intensive with heavy debt and leases, high fixed costs, thin
margins, and exposure to shocks, so the timing of debt and liquidity matters a lot.

**Q5. How does your project handle API keys?**
They live in a Git-ignored `.env` file and are loaded by pydantic-settings
into typed settings. The FRED key is a `SecretStr`, so it does not print in
logs, and blank values are treated as missing rather than as valid.

## 9. Gate (answer without notes)

Explain why a profitable company can still fail to repay a large maturity.
Use your own numerical example.
