"""Pipeline: mock SEC download -> raw file -> processed CSVs -> analysis records."""

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest

from debtwall.data_sources.sec_client import SecClient
from debtwall.ingestion.raw_store import RawStore
from debtwall.ingestion.sec_pipeline import (
    UnverifiedCompanyError,
    ingest_company,
    prepare_analysis_records,
    processed_paths,
)
from debtwall.models.company import CikVerification
from debtwall.models.financial_fact import Metric


@pytest.fixture
def verified_company(company):
    return company.model_copy(
        update={"cik_verification": CikVerification.VERIFIED, "verified_on": date(2026, 12, 25)}
    )


def mock_client(payload) -> SecClient:
    body = json.dumps(payload).encode()
    return SecClient(
        "Test t@example.com",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)),
        sleep=lambda s: None,
    )


def test_unverified_cik_is_refused(tmp_path: Path, company, companyfacts_payload) -> None:
    with pytest.raises(UnverifiedCompanyError, match="unverified"):
        ingest_company(mock_client(companyfacts_payload), RawStore(tmp_path / "raw"), company,
                       tmp_path / "processed")


def test_ingest_writes_raw_processed_and_issues(
    tmp_path: Path, verified_company, companyfacts_payload
) -> None:
    raw, result = ingest_company(
        mock_client(companyfacts_payload), RawStore(tmp_path / "raw"), verified_company,
        tmp_path / "processed",
    )
    assert json.loads(raw.content_path.read_bytes()) == companyfacts_payload
    paths = processed_paths(tmp_path / "processed", "FIXTURE")
    assert paths.facts.exists() and paths.maturities.exists()
    issues = paths.issues.read_text()
    assert raw.sha256 in issues
    assert "short_term_borrowings: no accepted XBRL tag" in issues
    assert len(result.facts) > 0


def test_prepare_analysis_records_end_to_end(
    tmp_path: Path, verified_company, companyfacts_payload
) -> None:
    ingest_company(mock_client(companyfacts_payload), RawStore(tmp_path / "raw"),
                   verified_company, tmp_path / "processed")
    log = tmp_path / "log.csv"
    log.write_text(
        "company_id,record_type,item,period_end,accession_number,scale,extracted_value,"
        "verified_value,outcome,document_location,verified_by,verified_on,reason\n"
        "FIXTURE,financial_fact,cash_and_cash_equivalents,2022-12-31,0000000001-23-000010,"
        "units,1300000000,,verified,10-K p.60,student,2026-12-25,\n",
        encoding="utf-8",
    )
    records = prepare_analysis_records(
        "FIXTURE", date(2023, 12, 31), tmp_path / "processed",
        manual_facts_path=tmp_path / "absent.csv", verification_log_path=log,
    )
    cash = next(f for f in records.facts
                if f.metric == Metric.CASH_AND_CASH_EQUIVALENTS and f.period_end == date(2022, 12, 31))
    assert cash.validation_status == "verified"
    assert cash.value == D(1_300_000_000)
    # 9-month and 3-month flows were dropped; FY2023 10-K facts are after the cutoff
    assert all(f.period_end != date(2023, 12, 31) for f in records.facts)
    assert records.fact_verification.applied == 1
    assert len(records.maturities) == 6
