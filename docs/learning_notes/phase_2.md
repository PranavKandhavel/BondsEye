# Phase 2: Corporate debt and credit analysis

> A draft for you to rewrite in your own words.

## 1. Why "total debt" isn't enough

Total debt says **how much**. A credit analyst also needs to know **when** it's
due, **what kind** it is, **what it costs** (and whether that cost can change),
**what was promised** (collateral, covenants), and **what else** is fixed
(leases).

## 2. Types of debt

| | Term loan | Revolver | Bond |
|---|---|---|---|
| Lender | Bank or syndicate | Banks | Many investors; tradable |
| Mechanics | Borrow once | Draw, repay, re-draw up to a limit | Borrow once |
| Repayment | Often amortizing | Drawn amount due at expiry | Usually bullet |
| Rate | Usually floating | Floating | Usually fixed |
| Renegotiation | Easier | Easier | Hard (many holders) |

**Bullet vs amortizing ($1,000m, 5 years):** amortizing pays 200 a year.
Bullet pays 1,000 in year 5, which is a mini debt wall.

**Revolver capacity:** available = commitment − drawn − letters of credit. Only
*committed* facilities count, and even then a covenant breach can block drawing.

## 3. Reading a maturity table

US GAAP requires disclosure of principal due in each of the next five years
plus "thereafter". Three traps:
1. It shows principal only. Interest is extra.
2. Face ≠ carrying. The table total is usually a little **above** balance sheet
   debt because of unamortized discount and issuance costs.
   Alpha Air: 7,600 vs 7,500 (1.33%).
3. "Thereafter" hides walls beyond year 5.

Cross-check: year 1 ≈ current portion of long-term debt.

## 4. Secured vs unsecured; fixed vs floating

- **Secured:** backed by collateral (aircraft, slots, loyalty programme).
  Cheaper. Lenders can seize the collateral on default.
- **Unencumbered assets** = room to raise secured debt in a crisis. Beta Air
  (92% secured) has little left to pledge.
- **Fixed:** a rate rise hurts only when the debt is refinanced.
- **Floating** (SOFR + margin): a rate rise hurts **immediately**.
  Example: $500m at SOFR + 3%, SOFR 1% → 5%, interest 20 → 40.

## 5. Credit spreads and covenants

**Indicative rate = benchmark (e.g. Treasury yield) + credit spread.** Spreads
widen when a company looks riskier, often just as it needs to refinance.

| Covenant | Tested | Example |
|---|---|---|
| Maintenance | Regularly | Minimum liquidity of $X |
| Incurrence | Only when acting | May issue debt only if leverage < Y |

A breach can trigger **acceleration**, making debt due now, and **cross-default**
to other debt. So the maturity table can understate near-term risk.

## 6. Liquidity risk vs refinancing risk

- **Liquidity risk:** not enough cash or available funding for *all*
  obligations as they fall due.
- **Refinancing risk:** maturing debt can't be replaced, or only at much worse
  terms. Two parts: **availability** and **cost**.
- **Refinancing need** (how much must be raised) ≠ **refinancing ability**
  (whether it can be).

## 7. Leases

| | Finance lease | Operating lease |
|---|---|---|
| Substance | Like a debt-financed purchase | Renting for part of the asset's life |
| Income statement | Depreciation + interest | Single lease cost in operating expenses |
| Balance sheet | ROU asset + lease liability | ROU asset + lease liability |

- Lease payments are fixed and contractual, so leases are debt-like.
- They aren't borrowings and don't need refinancing like a bond.
- A heavily leased airline can look under-levered if you look only at "debt".
- **Undiscounted ≠ present value.** Alpha Air operating leases: payments 2,100 −
  imputed interest 400 = liability 1,700.
- Sale-leaseback raises cash today but adds future lease obligations.

## 8. Alpha Air vs Beta Air (fictional sample, USD millions)

| | Alpha Air | Beta Air |
|---|---|---|
| Debt due in year 1 | 800 | **1,200** |
| Unrestricted cash (Phase 1) | 1,300 | 400 |
| Revolver headroom (commitment − drawn − LCs) | 1,500 | 50, and the facility expires in year 1 |
| Floating share of debt | ~20% | ~62% |
| Secured share of debt | ~64% | ~92% |
| Lease liabilities | 2,100 | 1,020 |

Beta Air has less total debt (3,050 vs 7,600 face), yet it is clearly the
greater refinancing risk: a year-1 wall, thin liquidity, floating-rate
exposure, and little left to pledge. *These liquidity figures are illustrative
arithmetic; formal metrics arrive in Phase 3.*

## 9. What was built

| Component | File |
|---|---|
| Debt, lease and facility models | `src/debtwall/models/debt.py` |
| Generic CSV loader (exact-header check) | `src/debtwall/ingestion/csv_loader.py` |
| Reconciliation checks | `src/debtwall/quality/debt_checks.py` |
| Sample data (5 files) | `data/sample/*_fy2025.csv` |
| Debt profile in the script | `scripts/validate_sample.py` |

Design choices:
- **Instrument repayments by bucket**, so instruments can be proven to sum to
  the maturity table.
- **Rates in percent with explicit names** (`fixed_rate_percent`) to avoid the
  0.045 vs 4.5 confusion. Values of 100 or more are rejected.
- **`unknown` is a valid value** for security, rate type and repayment type.
  We record ignorance instead of guessing.
- **Available revolver capacity isn't stored.** It's a calculation, so it
  belongs in Phase 3's metrics layer.
- **Tolerances are configurable and justified.** 3% for face vs carrying, 1 USD m
  for identities.

## 10. Interview questions

**Q1. How can two airlines with equal total debt have different refinancing risk?**
Timing (a wall vs spread-out maturities), available liquidity (cash plus
committed undrawn revolver), rate structure (floating debt reprices immediately),
collateral (unencumbered assets allow new secured borrowing) and covenants
(a breach can accelerate later maturities).

**Q2. Why doesn't the maturity table match balance sheet debt?**
The table shows face amounts to be repaid. The balance sheet shows carrying
amounts net of unamortized discounts and issuance costs. We reconcile the
difference and flag it if it exceeds a configured tolerance.

**Q3. When does a rate rise hurt fixed vs floating debt?**
Floating debt reprices at the next reset, immediately. Fixed debt is
unaffected until it matures and must be refinanced at the new rate.

**Q4. Why keep leases separate from borrowings?**
They're contractual and debt-like, but they aren't borrowed money and don't
need refinancing in the same way. Mixing them hides the distinction. We show
both, with an optional combined view.

**Q5. What is a covenant, and why does it matter for the debt wall?**
A promise in a loan agreement, such as a minimum liquidity level. A breach can
let lenders demand repayment immediately, which turns later maturities into
near-term ones.

## 11. Gate

Explain, without notes, how two airlines with equal total debt can have very
different refinancing risk. Use at least three distinct factors and your own numbers.
