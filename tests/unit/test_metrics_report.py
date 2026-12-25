"""End-to-end metric computation on the fictional sample data."""

from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest

from debtwall.ingestion.csv_loader import load_facts_from_csv, load_records_from_csv
from debtwall.metrics.inputs import build_company_inputs
from debtwall.metrics.report import MetricsConfig, compute_company_metrics
from debtwall.metrics.result import MetricStatus
from debtwall.models.debt import CreditFacility, DebtMaturityEntry
from debtwall.normalization.units import normalize_fact

SAMPLE = Path(__file__).parents[2] / "data" / "sample"
AS_OF = date(2025, 12, 31)


@pytest.fixture(scope="module")
def records():
    facts = [normalize_fact(f) for f in load_facts_from_csv(SAMPLE / "fictional_airlines_fy2025.csv")]
    maturities = load_records_from_csv(SAMPLE / "debt_maturities_fy2025.csv", DebtMaturityEntry)
    facilities = load_records_from_csv(SAMPLE / "credit_facilities_fy2025.csv", CreditFacility)
    return facts, maturities, facilities


def metrics_for(records, company_id: str, config: MetricsConfig = MetricsConfig()):
    facts, maturities, facilities = records
    inputs = build_company_inputs(facts, company_id, AS_OF, maturities, facilities)
    return compute_company_metrics(inputs, config)


def rounded(result, places: str = "0.01") -> D:
    assert result.value is not None
    return result.value.quantize(D(places))


def test_inputs_are_converted_from_thousands(records) -> None:
    facts, maturities, facilities = records
    beta = build_company_inputs(facts, "BETA", AS_OF, maturities, facilities)
    assert beta.cash_and_cash_equivalents == D(400)
    assert beta.facilities is not None and beta.facilities[0].commitment == D(300)
    assert beta.capital_expenditure is None  # missing in the sample, stays missing


def test_alpha_summary(records) -> None:
    m = metrics_for(records, "ALPHA")
    assert m["maturities_within_horizon"].value == D(800)
    assert m["cash_coverage"].value == D("1.625")
    assert m["liquidity_coverage"].value == D("3.5")
    assert m["interest_coverage"].value == D(3)
    assert m["total_borrowings"].value == D(7500)
    assert m["net_debt"].value == D(6200)
    assert m["debt_to_ebitda"].value == D("4.6875")
    assert m["free_cash_flow"].value == D(200)
    assert rounded(m["near_term_maturity_share"], "0.1") == D("10.5")


def test_beta_summary(records) -> None:
    m = metrics_for(records, "BETA")
    assert m["maturities_within_horizon"].value == D(1300)
    # Revolver expires within 12 months -> excluded -> liquidity = cash only
    assert m["committed_facility_headroom"].value == D(0)
    assert rounded(m["cash_coverage"]) == D("0.31")
    assert rounded(m["liquidity_coverage"]) == D("0.31")
    assert rounded(m["interest_coverage"]) == D("-0.28")
    assert m["debt_to_ebitda"].value == D("15.5")
    assert m["free_cash_flow"].status == MetricStatus.INSUFFICIENT_DATA
    assert rounded(m["near_term_maturity_share"], "0.1") == D("39.3")


def test_beta_including_expiring_revolver(records) -> None:
    # (400 + 50) / 1,300 = 0.346 -> 0.35
    config = MetricsConfig(include_facilities_expiring_within_horizon=True)
    m = metrics_for(records, "BETA", config)
    assert rounded(m["liquidity_coverage"]) == D("0.35")


def test_two_year_horizon_includes_revolver_expiring_after_year_one(records) -> None:
    # Alpha, 2 years: due 800 + 1,100 + 0 = 1,900; revolver expires 2028 (after
    # the 2027 horizon end) -> liquidity 2,800 / 1,900 = 1.47
    m = metrics_for(records, "ALPHA", MetricsConfig(horizon_years=2))
    assert m["maturities_within_horizon"].value == D(1900)
    assert rounded(m["liquidity_coverage"]) == D("1.47")


def test_missing_debt_data_propagates_as_insufficient(records) -> None:
    facts, _maturities, _facilities = records
    inputs = build_company_inputs(facts, "ALPHA", AS_OF, maturities=None, facilities=None)
    m = compute_company_metrics(inputs)
    for name in ("maturities_within_horizon", "cash_coverage", "liquidity_coverage",
                 "committed_facility_headroom", "near_term_maturity_share"):
        assert m[name].status == MetricStatus.INSUFFICIENT_DATA, name
    # Balance-sheet-only metrics are unaffected
    assert m["net_debt"].value == D(6200)


def test_every_result_records_formula_and_inputs(records) -> None:
    for result in metrics_for(records, "ALPHA").values():
        assert result.formula
        assert result.inputs
