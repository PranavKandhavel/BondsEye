# Phase 10: Final validation and interview preparation

> Built in "speedrun" mode. This phase adds no new finance. It checks that
> the whole system works, can be reproduced and can be explained.

## 1. What was added

| Deliverable | File |
|---|---|
| End-to-end test: simulated SEC payload → ingestion → manual items → point-in-time → backtest → label → outcome | `tests/integration/test_end_to_end.py` |
| Dashboard smoke test | `tests/integration/test_dashboard.py` |
| Verified demo workflow (PASS/FAIL checklist) | `scripts/demo_check.py` |
| System design | `docs/architecture.md` |
| Interview preparation and resume bullets | `docs/interview_guide.md` |
| Final methodology, assumptions and backtest record | `docs/methodology.md` §13, `docs/assumptions_and_limitations.md` §H, `docs/backtest_findings.md` |
| Complete README | `README.md` |

## 2. Concepts

### 2.1 End-to-end vs unit tests

- **Unit tests** check one formula with a hand-calculated answer. They're
  fast and precise, but each tests one piece.
- **End-to-end tests** check that the pieces connect. For example, a
  restatement filed after the cutoff must not reach the label, and that only
  shows up when ingestion, selection and analysis run together.

### 2.2 Data lineage and auditability

Lineage means you can point at any number on screen and trace it back:
dashboard → `CompanyAnalysis` → `MetricResult.inputs` → `NormalizedFact`
(with its transformation note) → `FinancialFact` (tag, accession, filing date)
→ the raw SEC JSON (with SHA-256) → the filing on sec.gov. An auditor or
interviewer can follow every step.

### 2.3 Reproducibility

Same code + same inputs + same configuration → same output. It's guaranteed
by immutable raw files (checksums), configs under version control (hashes in
the manifest), deterministic ordering (the ranked list, sorted manifests) and
the backtest fingerprint.

## 3. Pre-demo routine

```powershell
python -m pytest            # all unit + integration tests
python scripts/demo_check.py  # 15 PASS lines expected
streamlit run app/dashboard.py
```

## 4. Honest status of the project

| Area | Status |
|---|---|
| Phases 0–8 code and tests | Done |
| SEC / FRED clients | Built and tested with simulated responses; **not yet run live** (no `.env`) |
| Dashboard data | **Fictional sample only**; not yet connected to SEC/FRED output |
| Spirit backtest | Machinery done; **real run pending** manual extraction and verification |
| Open analyst choices | Cash buffer (default 0); company-specific spreads; LTM figures |

## 5. What to build next (in priority order)

1. **Run the Spirit backtest on real data** (`docs/backtest_findings.md` §2).
2. **LTM (last-twelve-months) figures** from 10-Qs, to cut the 12-month staleness.
3. **Connect real data to the dashboard** (a dataset selector: sample / SEC + FRED).
4. **Add comparators** (Southwest, then Delta / United / American) for a
   false-positive check.
5. A lease-adjusted view (EBITDAR, lease-adjusted leverage) as a second lens.

## 6. Interview questions

1. **Walk me through your system end to end.** Use `docs/architecture.md`
   section 2: sources → raw → normalized → point-in-time → metrics → rates →
   stress → risk → dashboard, report and backtest.
2. **How do you know it works end to end?** An integration test feeds a
   simulated SEC filing with deliberate traps (amendment, restatement,
   untagged bucket, wrong-signed capex) through every layer and checks the
   label and the values used.
3. **How would an auditor check a number?** Follow the lineage chain in
   section 2.2. Every hop is stored.
4. **What's not finished, and why?** The real Spirit run, because maturity
   tables need hand extraction and verification, which I won't shortcut by
   guessing figures.
5. **What did you learn?** (Your own answer. For example: that data timing
   and definitions matter more than clever formulas, and that saying what a
   model can't do is part of the result.)

## 7. Gate: mock interview

Use `docs/interview_guide.md` section 6. You pass when you can explain the
project from the business problem through data, accounting, formulas,
assumptions, architecture, testing, results and limitations, without notes.
