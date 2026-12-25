"""Show one company's metrics with full data lineage, as known at a cutoff date.

Run from the project root (after scripts/ingest_sec.py), e.g.:
    python scripts/sec_report.py --company SPIRIT --period-end 2022-12-31 --cutoff 2023-12-31

Prints, for the fiscal year ending --period-end and using only filings made
on or before --cutoff:
  1. every source fact used: value, XBRL tag, form, accession, filing date,
     validation status
  2. the debt maturity table
  3. the Phase 3 metrics
  4. revisions, conflicts and the material items still awaiting verification
"""

import argparse
import sys
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from debtwall.ingestion.csv_loader import load_records_from_csv
from debtwall.ingestion.sec_pipeline import prepare_analysis_records
from debtwall.metrics.inputs import build_company_inputs
from debtwall.metrics.report import compute_company_metrics
from debtwall.metrics.result import MetricUnit
from debtwall.models.debt import CreditFacility
from debtwall.normalization.units import normalize_fact, to_usd_millions
from debtwall.quality.verification import pending_verification

ROOT = Path(__file__).parents[1]


def load_manual_facilities(
    company_id: str, period_end: date, cutoff: date
) -> list[CreditFacility] | None:
    """Credit facilities entered by hand from the 10-K (not in Company Facts).

    Returns None (facility data not collected -> "insufficient data") unless
    the company has at least one entry for this balance-sheet date that was
    public by the cutoff.
    """
    path = ROOT / "data/manual/credit_facilities.csv"
    if not path.exists():
        return None
    rows = [
        f for f in load_records_from_csv(path, CreditFacility)
        if f.company_id == company_id and f.as_of_date == period_end and f.filing_date <= cutoff
    ]
    return rows or None


def millions(value: Decimal | None) -> str:
    return "-" if value is None else f"{value.quantize(Decimal('0.1'), ROUND_HALF_UP):,}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--company", required=True)
    parser.add_argument("--period-end", required=True, type=date.fromisoformat)
    parser.add_argument("--cutoff", required=True, type=date.fromisoformat)
    args = parser.parse_args()
    if args.cutoff < args.period_end:
        print("cutoff is before period-end: no filing for that period can exist yet")
        return 1

    records = prepare_analysis_records(
        args.company, args.cutoff, ROOT / "data/processed/sec",
        manual_facts_path=ROOT / "data/manual/manual_facts.csv",
        verification_log_path=ROOT / "data/verification/verification_log.csv",
        manual_maturities_path=ROOT / "data/manual/debt_maturities.csv",
    )
    facilities = load_manual_facilities(args.company, args.period_end, args.cutoff)
    period_facts = [f for f in records.facts if f.period_end == args.period_end]
    period_maturities = [m for m in records.maturities if m.as_of_date == args.period_end]
    if not period_facts:
        print(f"No facts for {args.company} ending {args.period_end} filed by {args.cutoff}. "
              "Did you run scripts/ingest_sec.py?")
        return 1

    print(f"== {args.company}: fiscal period ending {args.period_end}, information cutoff {args.cutoff} ==")
    print(f"Filings after the cutoff ignored: {records.fact_selection.excluded_after_cutoff} fact observations\n")

    print("1. Source facts (USD millions)")
    print(f"   {'metric':32} {'value':>10}  {'form':7} {'accession':22} {'filed':10}  "
          f"{'status':10} tag")
    for f in sorted(period_facts, key=lambda f: f.metric):
        print(f"   {f.metric:32} {millions(normalize_fact(f).value_usd_millions):>10}  "
              f"{f.form_type or 'manual':7} {f.accession_number or '-':22} {f.filing_date}  "
              f"{f.validation_status:10} {f.xbrl_tag or f.extraction_method}")

    print("\n2. Debt maturity table (principal, USD millions)")
    for m in sorted(period_maturities, key=lambda m: m.bucket):
        value = None if m.principal is None else to_usd_millions(m.principal, m.scale, m.currency)
        print(f"   {m.bucket:11} {millions(value):>10}  {m.status:9} {m.validation_status}")
    if not period_maturities:
        print("   (none extracted: enter the table manually from the 10-K debt note)")

    inputs = build_company_inputs([normalize_fact(f) for f in records.facts], args.company,
                                  args.period_end, period_maturities or None, facilities=facilities)
    facility_note = (
        f"{len(facilities)} credit facility record(s) from data/manual/credit_facilities.csv"
        if facilities else
        "no credit facilities entered (not in Company Facts) -> headroom is insufficient data"
    )
    print(f"\n3. Metrics ({facility_note})")
    for result in compute_company_metrics(inputs).values():
        if result.value is None:
            shown = result.status.replace("_", " ")
        elif result.unit == MetricUnit.TIMES:
            shown = f"{result.value.quantize(Decimal('0.01'), ROUND_HALF_UP)}x"
        elif result.unit == MetricUnit.PERCENT:
            shown = f"{result.value.quantize(Decimal('0.1'), ROUND_HALF_UP)}%"
        else:
            shown = millions(result.value)
        note = result.explanation or "; ".join(result.warnings)
        print(f"   {result.name:30} {shown:>18}  {note}")

    print("\n4. Review items")
    for r in records.fact_selection.revisions:
        if r.key[3] == args.period_end:
            print(f"   revision {r.key[1]}: {r.earlier_value} ({r.earlier_accession}) -> "
                  f"{r.selected_value} ({r.selected_accession})")
    for c in records.fact_selection.conflicts:
        print(f"   UNRESOLVED CONFLICT {c.key}: {c.values}")
    pending = pending_verification(period_facts, period_maturities)
    print(f"   {len(pending)} material items awaiting verification:")
    for line in pending:
        print(f"     {line}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
