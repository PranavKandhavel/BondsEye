"""Load, normalize and quality-check the fictional sample datasets.

Run from the project root:  python scripts/validate_sample.py
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.metrics.inputs import build_company_inputs
from debtwall.metrics.report import MetricsConfig, compute_company_metrics
from debtwall.metrics.result import MetricResult, MetricUnit
from debtwall.models.debt import (
    BUCKET_ORDER,
    CreditFacility,
    DebtInstrument,
    DebtMaturityEntry,
    LeaseLiabilitySummary,
    LeaseMaturityEntry,
)
from debtwall.normalization.units import NormalizedFact, normalize_fact, to_usd_millions
from debtwall.quality.checks import (
    CheckResult,
    check_balance_sheet_identity,
    find_duplicate_facts,
    find_unreported_facts,
)
from debtwall.quality.debt_checks import (
    check_instruments_roll_up,
    check_lease_liabilities_vs_balance_sheet,
    check_lease_present_values,
    check_maturities_vs_balance_sheet,
    check_year_one_vs_current_portion,
)

SAMPLE = Path(__file__).parents[1] / "data" / "sample"
PERIOD_END = date(2025, 12, 31)


def print_check(result: CheckResult) -> None:
    print(f"  [{result.status.upper():12}] {result.check_name}: {result.message}")


def print_financial_statements(normalized: list[NormalizedFact]) -> None:
    for company_id in sorted({nf.fact.company_id for nf in normalized}):
        rows = [nf for nf in normalized if nf.fact.company_id == company_id]
        print(f"== {rows[0].fact.company_name}  (reported in {rows[0].fact.scale}) ==")
        print(f"{'metric':34} {'reported':>12} {'USD m':>10}  status")
        for nf in rows:
            reported = "-" if nf.fact.value is None else f"{nf.fact.value:,}"
            usd_m = "-" if nf.value_usd_millions is None else f"{nf.value_usd_millions:,.0f}"
            print(f"{nf.fact.metric:34} {reported:>12} {usd_m:>10}  {nf.fact.status}")
        print_check(check_balance_sheet_identity(normalized, company_id, PERIOD_END))
        print()


def usd_m(value: Decimal, record: DebtInstrument | CreditFacility | DebtMaturityEntry) -> Decimal:
    return to_usd_millions(value, record.scale, record.currency)


def print_debt_profile(company_id: str, normalized: list[NormalizedFact]) -> None:
    maturities = load_records_from_csv(SAMPLE / "debt_maturities_fy2025.csv", DebtMaturityEntry)
    instruments = load_records_from_csv(SAMPLE / "debt_instruments_fy2025.csv", DebtInstrument)
    leases = load_records_from_csv(SAMPLE / "lease_maturities_fy2025.csv", LeaseMaturityEntry)
    summaries = load_records_from_csv(
        SAMPLE / "lease_liability_summaries_fy2025.csv", LeaseLiabilitySummary
    )
    facilities = load_records_from_csv(SAMPLE / "credit_facilities_fy2025.csv", CreditFacility)

    print(f"== {company_id}: debt profile at {PERIOD_END} (USD millions) ==")
    print("Maturity table (principal, face amount):")
    by_bucket = {m.bucket: m for m in maturities if m.company_id == company_id}
    for bucket in BUCKET_ORDER:
        entry = by_bucket[bucket]
        amount = usd_m(entry.principal, entry) if entry.principal is not None else None
        bar = "#" * int(amount / 100) if amount is not None else ""
        print(f"  {bucket:11} {amount if amount is not None else '-':>8}  {bar}")

    print("Instruments:")
    for inst in (i for i in instruments if i.company_id == company_id):
        rate = (
            f"{inst.fixed_rate_percent}% fixed"
            if inst.fixed_rate_percent is not None
            else f"{inst.benchmark} + {inst.margin_percent}%"
        )
        print(
            f"  {inst.instrument_id:3} {inst.name:42} {usd_m(inst.principal_outstanding, inst):>7} "
            f"{inst.security:9} {inst.repayment_type:10} {rate}"
        )

    for fac in (f for f in facilities if f.company_id == company_id):
        print(
            f"Credit facility {fac.facility_id}: commitment {usd_m(fac.commitment, fac)}, drawn "
            f"{usd_m(fac.drawn, fac)}, letters of credit {usd_m(fac.letters_of_credit, fac)}, "
            f"expires {fac.maturity_date}, committed={fac.committed}"
        )

    print("Reconciliation checks:")
    print_check(check_maturities_vs_balance_sheet(maturities, normalized, company_id, PERIOD_END))
    print_check(check_year_one_vs_current_portion(maturities, normalized, company_id, PERIOD_END))
    print_check(check_instruments_roll_up(instruments, maturities, company_id, PERIOD_END))
    print_check(check_lease_present_values(leases, summaries, company_id, PERIOD_END))
    print_check(
        check_lease_liabilities_vs_balance_sheet(summaries, normalized, company_id, PERIOD_END)
    )
    print()


def format_metric(result: MetricResult) -> str:
    # Rounding happens only for display, half up (1.625 -> 1.63). Python's
    # default for Decimal is half-to-even ("banker's rounding": 1.625 -> 1.62).
    if result.value is None:
        return result.status.replace("_", " ")
    if result.unit == MetricUnit.TIMES:
        return f"{result.value.quantize(Decimal('0.01'), ROUND_HALF_UP)}x"
    if result.unit == MetricUnit.PERCENT:
        return f"{result.value.quantize(Decimal('0.1'), ROUND_HALF_UP)}%"
    return f"{result.value.quantize(Decimal('1'), ROUND_HALF_UP):,}"


def print_metrics(normalized: list[NormalizedFact], config: MetricsConfig) -> None:
    maturities = load_records_from_csv(SAMPLE / "debt_maturities_fy2025.csv", DebtMaturityEntry)
    facilities = load_records_from_csv(SAMPLE / "credit_facilities_fy2025.csv", CreditFacility)
    companies = ("ALPHA", "BETA")
    results = {
        c: compute_company_metrics(
            build_company_inputs(normalized, c, PERIOD_END, maturities, facilities), config
        )
        for c in companies
    }
    print(
        f"== Metrics at {PERIOD_END} (USD millions unless shown; horizon {config.horizon_years} "
        f"year(s); facilities expiring in horizon "
        f"{'included' if config.include_facilities_expiring_within_horizon else 'excluded'}) =="
    )
    print(f"{'metric':30} {'ALPHA':>20} {'BETA':>20}")
    for name in results["ALPHA"]:
        row = "".join(f" {format_metric(results[c][name]):>20}" for c in companies)
        print(f"{name:30}{row}")
    print("Notes:")
    for c in companies:
        for result in results[c].values():
            for note in (*result.warnings, result.explanation):
                if note and not note.startswith("horizon"):
                    print(f"  {c} {result.name}: {note}")
    print()


def main() -> None:
    facts = load_facts_from_csv(SAMPLE / "fictional_airlines_fy2025.csv")
    normalized = [normalize_fact(fact) for fact in facts]
    print(f"Loaded and validated {len(facts)} financial-statement facts\n")
    print_financial_statements(normalized)

    for company_id in ("ALPHA", "BETA"):
        print_debt_profile(company_id, normalized)

    print_metrics(normalized, MetricsConfig())

    print(f"Duplicate facts: {find_duplicate_facts(facts) or 'none'}")
    print("Facts without a value (need review):")
    for fact in find_unreported_facts(facts):
        print(f"  - {fact.company_id} {fact.metric}: {fact.status} ({fact.notes})")


if __name__ == "__main__":
    main()
