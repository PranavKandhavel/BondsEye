# Phase 7: Risk classification and prioritization

> Built in "speedrun" mode: read this to learn the phase on your own. Rules
> are in `docs/methodology.md` section 11, and thresholds are in
> `config/risk_thresholds.toml`.

## 1. The problem in one paragraph

Phases 3–6 produce about twenty numbers per company. An analyst covering
dozens of airlines needs to know **which companies to look at first, and
why**. Phase 7 turns the numbers into a **screening label** plus the
**reasons** for it, using rules simple enough to read out loud. It is
deliberately *not* a credit rating and *not* a prediction.

## 2. Concepts from first principles

### 2.1 Screening vs rating

| | Screening (this tool) | Credit rating (S&P, Moody's, a bank's internal rating) |
|---|---|---|
| Purpose | Decide where to spend analyst time | A formal opinion of default risk, used for pricing, regulation and limits |
| Inputs | A few public ratios | Full financials, management meetings, industry, legal structure, projections |
| Output | Safe / Watch / At risk / Insufficient data | A scale (AAA … D) with a defined default-probability meaning |
| Who decides | Rules | A committee of analysts |

A screening flag says "look closer". It never says "will default" or "safe to lend".

### 2.2 Quantitative vs qualitative risk

The rules only see numbers. They can't see a blocked merger, a grounded
engine type, a labour strike, lender relationships, or management quality.
These often decide outcomes in airline distress. That's why every label
links back to an analyst's review rather than replacing it.

### 2.3 Thresholds and calibration

A threshold is where a measure moves from "fine" into "watch" or "risk". Two
honest ways to set one:
1. **Judgement**, with a written rationale (what we did). Example: "below 1.0×
   liquidity coverage, the company can't repay what's due from its own
   resources." That's true by arithmetic.
2. **Calibration** on many historical companies and outcomes. Calibrating on
   **one** famous case (Spirit) and then claiming the model "predicted" it is
   circular. CLAUDE.md section 7 forbids presenting it that way.

### 2.4 False positives and false negatives

- **False positive:** flagged, but the company was fine (it refinanced
  easily, or got an equity injection).
- **False negative:** not flagged, but it ran into trouble (for example,
  because the problem was operational).

Tighter thresholds give more false positives and fewer false negatives. A bank
screening tool usually accepts more false positives, because a wasted review
costs less than a missed problem.

### 2.5 Need vs suitability

A company with $1.3bn due next year **needs** financing. That makes it either a
potential client (a bank earns fees and interest) **or** a credit risk.
Combining the size of the need with the risk label gives the *relationship
view*: "discuss refinancing" vs "credit review first".

## 3. The rules in words

For each of five dimensions, the code compares one measure with two
thresholds:

| Dimension | Question it answers | Measure | Watch | At risk |
|---|---|---|---|---|
| Liquidity | Can it repay what is due soon from its own resources? | (cash + undrawn committed lines) / due within horizon | < 1.5× | < 1.0× |
| Stressed coverage | After refinancing at today's rates, do earnings cover interest? | EBIT / stressed interest (`base`) | < 2.5× | < 1.5×, or any operating loss |
| Leverage | Is the debt large relative to earnings? | Borrowings / EBITDA | > 4× | > 6×, or EBITDA ≤ 0 |
| Concentration | Is the debt bunched into one year? | Largest single year / all maturities | > 30% | never on its own |
| Funding gap | If lenders refinance only half, is there cash to repay the rest? | Liquidity − unrefinanced principal (`adverse`) | — | < 0 |

Combining them: **any At risk → At risk. Otherwise any missing → Insufficient
data. Otherwise any Watch → Watch. Otherwise Safe.**

## 4. Worked example: the fictional sample

**Beta: At risk** (4 At-risk drivers, 1 Watch):
- Liquidity 400 / 1,300 = **0.31×** < 1.0×
- EBIT −50: operating loss
- Borrowings / EBITDA 3,100 / 200 = **15.5×** > 6×
- Adverse: 400 − 600 unrefinanced = **−200** < 0
- Watch: 39.3% of maturities fall in year 1 (> 30%)
- Need: 1,300 due (≥ 500, so large). Priority: **Credit review first**.

**Alpha: Watch** (1 driver):
- Leverage 7,500 / 1,600 = **4.69×**, between 4× and 6×
- No flag: liquidity 3.50×, stressed coverage 2.75×, peak-year 15.8%, adverse
  liquidity +2,400
- Need: 800 due, so large. Priority: **Discuss refinancing**.

Alpha's summary sentence, as the system writes it:
> "Watch — Borrowings are 4.69x EBITDA, which is in the Watch band (At risk
> above 6.00x; Watch above 4.00x). No flag on: liquidity vs maturities,
> interest coverage after refinancing stress, maturity concentration, funding
> gap if lenders refinance only part."

**Try it:** in the dashboard, raise the base spread to 2,000 bps. Alpha's
stressed coverage drops below 2.5× and gains a second Watch driver.

## 5. Decision log

| Decision | Alternatives rejected | Why |
|---|---|---|
| Rule-based, five dimensions | A weighted score; machine learning | Every label can be explained in one sentence. There are far too few defaults to train ML on. CLAUDE.md requires starting with rules |
| Worst-of combination | An average or points score | One fatal weakness (no cash) shouldn't be averaged away by strengths elsewhere. Simpler to defend |
| At risk beats Insufficient data | Insufficient always wins | If we already know there's a funding gap, missing capex data doesn't make the company less worrying |
| Insufficient beats Watch and Safe | Ignore missing dimensions | Project rule: missing data never produces a reassuring label |
| A value exactly at a threshold gets the better label | Worse label | Any rule works if it's stated and tested. "Below 1.5× is Watch" reads naturally. Boundary tests pin it down |
| Operating loss → At risk using EBIT's sign | Use the negative ratio | Settles the Phase 6 open question: the negative ratio ranks backwards, so it never decides a label |
| EBITDA ≤ 0 → At risk | Treat "not meaningful" as missing | Negative EBITDA isn't missing data. It's a severe condition |
| Concentration capped at Watch | Allow At risk | A wall is dangerous only if the company can't refinance or repay it, and the liquidity and funding-gap rules measure that |
| Coverage tested on `base`, funding gap on `adverse` | One scenario for all | Base tests the *cost* of refinancing at normal terms. Adverse tests *availability* (only 50% refinanced) |
| Cash buffer configurable, default 0 | Hard-code a buffer | It's an open analyst choice (see assumptions F.2). 0 is the least strict setting, which the docs flag |
| Thresholds in TOML with a required rationale | Hard-coded constants | CLAUDE.md: configurable, justified, documented, tested. Loading fails without a rationale |
| Separate need and relationship views | One "priority" score | Keeps "how much they need" apart from "how risky they are" |

## 6. Code walkthrough

1. `config/risk_thresholds.toml`: the thresholds and rationales.
2. `src/debtwall/risk/config.py`: loading and validation (threshold order, rationale required).
3. `src/debtwall/risk/rules.py`: `label_lower_is_worse` / `label_higher_is_worse`
   (the boundary logic), one `assess_*` function per dimension, and `overall_label`.
4. `src/debtwall/risk/assessment.py`: `refinancing_need`, `relationship_priority`,
   `summary_sentence`, `assess_company` and `ranked_review_list`.
5. `src/debtwall/analysis.py`: where the risk layer is called with real metric
   and stress results.
6. Tests: `tests/unit/test_risk.py` (every boundary and path) and
   `tests/unit/test_analysis.py` (the sample results above).

## 7. Things to check yourself

1. Would you set liquidity Watch at 1.5×? Airlines often hold cash equal to
   15–25% of annual revenue for operations. Think about whether a cash buffer
   should replace or add to the 1.5×.
2. Decide the cash buffer (assumptions F.2) **before** running the Spirit
   backtest, and write down why.
3. Find one case where the label and your own judgement disagree, and explain
   which one you'd trust and why.

## 8. Interview questions

1. **Why did Beta get "At risk"?** Four independent drivers: liquidity covers
   only 0.31× of what's due, it has an operating loss, borrowings are 15.5×
   EBITDA, and in the adverse case it would be $200m short. Any one of these
   is enough.
2. **Is "At risk" a rating? Will Beta default?** No. It's a flag that Beta
   deserves a full credit review. A rating needs qualitative analysis and
   projections. Many flagged companies refinance successfully.
3. **Where do your thresholds come from?** They're analyst judgements, each
   with a written rationale. Some follow from arithmetic (below 1.0× liquidity
   coverage), and others reflect general practice for a cyclical industry.
   They're configurable, and they were not tuned to the Spirit outcome.
4. **Why not an average score?** Averaging hides a fatal weakness. A company
   with great margins but no cash to repay next month's maturity is still in
   trouble.
5. **What happens with missing data?** The dimension is "Insufficient data".
   The overall label can't be Safe or Watch, though it can still be At risk
   if another dimension already shows a serious problem.

## 9. Gate question (answer without notes)

*Defend Alpha's "Watch" label: name the driver, the value and the threshold,
say what would turn it into "At risk", and explain why the label is not a
credit rating.*
