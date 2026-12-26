"""Verified demo workflow: run every offline step and print a PASS/FAIL checklist.

Run from the project root before a demo or interview:
    python scripts/demo_check.py

Steps (all offline, fictional sample data):
  1. Data-quality checks on the sample (balance sheet, duplicates, reconciliations)
  2. Full analysis pipeline (metrics -> scenario rates -> stress -> risk labels)
  3. Expected screening labels (Alpha Watch, Beta At risk)
  4. Company notes render
  5. Dashboard starts and reacts to a control (Streamlit AppTest)
Exit code 0 only if every step passes.
"""

import sys
import tempfile
from decimal import Decimal
from pathlib import Path

from debtwall.analysis import analyse_all, illustrative_market_inputs, load_sample_dataset
from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.models.debt import DebtInstrument, LeaseLiabilitySummary
from debtwall.quality.checks import (
    CheckStatus,
    check_balance_sheet_identity,
    find_duplicate_facts,
)
from debtwall.quality.debt_checks import (
    check_instruments_roll_up,
    check_lease_present_values,
    check_maturities_vs_balance_sheet,
)
from debtwall.rates.scenarios import load_scenario_set
from debtwall.reporting.company_note import render_company_note
from debtwall.risk.config import load_risk_config
from debtwall.risk.rules import RiskLabel

ROOT = Path(__file__).parents[1]
SAMPLE = ROOT / "data" / "sample"
results: list[tuple[str, bool, str]] = []


def record(step: str, ok: bool, detail: str = "") -> None:
    results.append((step, ok, detail))


def main() -> int:
    ds = load_sample_dataset()
    facts = [nf.fact for nf in ds.facts]
    normalized = list(ds.facts)
    instruments = load_records_from_csv(SAMPLE / "debt_instruments_fy2025.csv", DebtInstrument)
    summaries = load_records_from_csv(SAMPLE / "lease_liability_summaries_fy2025.csv",
                                      LeaseLiabilitySummary)

    # 1. Data quality (NOT_ASSESSED is acceptable: it means "flagged for review", not wrong)
    record("no duplicate facts", not find_duplicate_facts(facts))
    for cid in ds.company_ids:
        for check in (
            check_balance_sheet_identity(normalized, cid, ds.as_of_date),
            check_maturities_vs_balance_sheet(list(ds.maturities), normalized, cid, ds.as_of_date),
            check_instruments_roll_up(instruments, list(ds.maturities), cid, ds.as_of_date),
            check_lease_present_values(list(ds.lease_maturities), summaries, cid, ds.as_of_date),
        ):
            record(f"{cid} {check.check_name}", check.status != CheckStatus.FAIL, check.message)

    # 2-3. Pipeline and expected labels
    ss, rc = load_scenario_set(), load_risk_config()
    market = illustrative_market_inputs(ss, ds.as_of_date, Decimal("3.80"), Decimal("4.30"))
    analyses = {a.company_id: a for a in analyse_all(ds, market, ss, rc)}
    record("pipeline runs for every company", set(analyses) == set(ds.company_ids))
    for cid, expected in (("ALPHA", RiskLabel.WATCH), ("BETA", RiskLabel.AT_RISK)):
        got = analyses[cid].assessment.label
        record(f"{cid} label is {expected.value}", got == expected, f"got {got.value}")

    # 4. Reports
    with tempfile.TemporaryDirectory() as tmp:
        for cid, a in analyses.items():
            html = render_company_note(a)
            (Path(tmp) / f"{cid}.html").write_text(html, encoding="utf-8")
            record(f"{cid} note renders with disclaimer", "Not a credit rating" in html)

    # 5. Dashboard
    try:
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(ROOT / "app" / "dashboard.py"), default_timeout=60).run()
        at.sidebar.slider(key="base_spread").set_value(1000).run()
        record("dashboard runs and reacts to a control", not at.exception,
               "; ".join(str(e.value) for e in at.exception))
    except ImportError:
        record("dashboard runs", False, 'install with: pip install -e ".[dashboard]"')

    width = max(len(s) for s, _, _ in results)
    for step, ok, detail in results:
        print(f"[{'PASS' if ok else 'FAIL'}] {step:{width}}  {detail if not ok else ''}")
    failed = sum(not ok for _, ok, _ in results)
    print(f"\n{len(results) - failed}/{len(results)} checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
