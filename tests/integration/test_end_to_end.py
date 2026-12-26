"""End to end, offline: simulated SEC Company Facts -> ingestion -> manual items ->
verification -> point-in-time selection -> backtest -> screening label -> outcome.

Uses the synthetic "Fixture Air" payload (tests/conftest.py), which contains a
10-K/A filed BEFORE the cutoff and a restatement filed AFTER it.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from debtwall.analysis import MarketInputs
from debtwall.backtest.outcome import Outcome, compare_with_outcome
from debtwall.backtest.runner import BacktestInputs, BacktestSpec, run_backtest
from debtwall.data_sources.sec_client import SecClient
from debtwall.ingestion.csv_loader import write_records_to_csv
from debtwall.ingestion.fred_observations import BenchmarkObservation
from debtwall.ingestion.raw_store import RawStore
from debtwall.ingestion.sec_pipeline import ingest_company, prepare_analysis_records
from debtwall.models.company import CikVerification
from debtwall.models.debt import CreditFacility, DebtMaturityEntry
from debtwall.models.financial_fact import FinancialFact
from debtwall.rates.benchmarks import select_benchmark
from debtwall.rates.scenarios import load_scenario_set
from debtwall.risk.config import load_risk_config
from debtwall.risk.rules import Dimension, RiskLabel

D = Decimal
CUTOFF, FY22 = date(2023, 12, 31), date(2022, 12, 31)
A22 = "0000000001-23-000010"  # FY2022 10-K, filed 2023-02-15
SOURCE = "Fixture Air FY2022 10-K (synthetic test filing)"


def mock_sec(payload) -> SecClient:
    body = json.dumps(payload).encode()
    return SecClient("Test t@example.com", sleep=lambda s: None,
                     transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))


def manual_files(folder: Path) -> tuple[Path, Path]:
    """Items a person would read from the 10-K because Company Facts lacks them."""
    common = {"cik": "0000000001", "accession_number": A22, "form_type": "10-K",
              "company_id": "FIXTURE", "scale": "millions", "currency": "USD",
              "filing_date": date(2023, 2, 15), "source": SOURCE}
    facts = folder / "manual_facts.csv"
    write_records_to_csv(facts, [FinancialFact(
        **common, company_name="Fixture Air", metric="short_term_borrowings",
        period_start=None, period_end=FY22, value=D(0), status="reported",
        notes="Balance sheet shows no short-term borrowings")])
    maturities = folder / "debt_maturities.csv"
    write_records_to_csv(maturities, [DebtMaturityEntry(
        **common, as_of_date=FY22, bucket="thereafter", principal=D(2600), status="reported",
        notes="'Thereafter' row of the debt maturity table (untagged in XBRL)")])
    return facts, maturities


def market() -> MarketInputs:
    def sel(series_id: str, value: str):
        obs = BenchmarkObservation(series_id, date(2023, 12, 29), D(value), CUTOFF, CUTOFF,
                                   None, "simulated FRED vintage 2023-12-31")
        return select_benchmark([obs], series_id, CUTOFF)
    return MarketInputs(sel("DGS5", "3.84"), sel("SOFR", "5.38"))


@pytest.fixture
def result(tmp_path: Path, company, companyfacts_payload):
    verified = company.model_copy(update={"cik_verification": CikVerification.VERIFIED,
                                          "verified_on": date(2026, 12, 25)})
    processed = tmp_path / "processed"
    ingest_company(mock_sec(companyfacts_payload), RawStore(tmp_path / "raw"), verified, processed)
    facts_csv, maturities_csv = manual_files(tmp_path)
    records = prepare_analysis_records("FIXTURE", CUTOFF, processed, facts_csv,
                                       tmp_path / "no_log.csv", maturities_csv)
    facility = CreditFacility(
        company_id="FIXTURE", as_of_date=FY22, scale="millions", currency="USD",
        filing_date=date(2023, 2, 15), source=SOURCE, facility_id="RCF", name="Revolver",
        committed=True, security="secured", commitment=D(500), drawn=D(0),
        letters_of_credit=D(0), maturity_date=date(2026, 6, 30))
    spec = BacktestSpec("fixture_2023", "FIXTURE", CUTOFF, FY22, 1, "e2e")
    inputs = BacktestInputs(tuple(records.facts), tuple(records.maturities), (facility,))
    return run_backtest(spec, inputs, market(), load_scenario_set(), load_risk_config())


def test_point_in_time_values_were_used(result) -> None:
    facts = {r["metric"]: r for r in result.manifest["inputs"]["facts"]}
    # Original FY2022 EBIT 400, not the 380 restated in the 10-K filed 2024-02-14.
    assert facts["operating_income"]["value"] == "400000000"
    # The 10-K/A filed 2023-04-01 (before the cutoff) corrected current debt to 820.
    assert facts["current_portion_long_term_debt"]["value"] == "820000000"
    assert facts["current_portion_long_term_debt"]["form_type"] == "10-K/A"
    assert all(r["filing_date"] <= "2023-12-31" for r in result.manifest["inputs"]["facts"])


def test_full_chain_produces_explained_label(result) -> None:
    a = result.analysis
    dims = {d.dimension: d for d in a.assessment.dimensions}
    # Liquidity: (1,300 cash + 500 undrawn) / (800 year-1 + 0 short-term) = 2.25x -> no flag.
    assert dims[Dimension.LIQUIDITY].value == D("2.25")
    # Leverage: (0 + 820 + 6,700) / (400 + 100) = 15.04x -> At risk.
    assert dims[Dimension.LEVERAGE].value == D("15.04")
    assert a.assessment.label == RiskLabel.AT_RISK
    # No instrument terms in Company Facts -> schedule-level stress with estimated rate.
    assert a.stress["base"].method == "schedule_level"
    assert any("ESTIMATE" in w for w in a.stress["base"].warnings)
    # Capex was reported with the wrong sign -> excluded -> free cash flow not invented.
    assert a.metrics["free_cash_flow"].value is None


def test_outcome_comparison_is_a_separate_step(result) -> None:
    c = compare_with_outcome(result, Outcome("FIXTURE", "Chapter 11 bankruptcy filing",
                                             date(2024, 11, 18), "synthetic", "test"))
    assert c.lead_time_days == 323
    assert "not evidence that the model predicted" in c.statement
