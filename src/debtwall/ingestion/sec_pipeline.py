"""Orchestrates SEC ingestion and prepares point-in-time records for analysis.

  download (cached raw JSON) -> extract -> processed CSVs        [ingest_company]
  processed CSVs + manual facts + verification log
      -> apply verifications -> select as of cutoff -> annual    [prepare_analysis_records]
"""

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from debtwall.data_sources.sec_client import SecClient, company_facts_url, format_cik
from debtwall.ingestion.companyfacts import ExtractionResult, extract_company_facts
from debtwall.ingestion.csv_loader import load_records_from_csv, write_records_to_csv
from debtwall.ingestion.point_in_time import (
    Selection,
    annual_periods_only,
    select_facts_as_of,
    select_maturities_as_of,
)
from debtwall.ingestion.raw_store import RawRecord, RawStore, fetch_with_cache
from debtwall.models.company import CikVerification, Company
from debtwall.models.debt import DebtMaturityEntry
from debtwall.models.financial_fact import FinancialFact
from debtwall.models.verification import VerificationEntry
from debtwall.quality.verification import (
    VerificationReport,
    apply_fact_verifications,
    apply_maturity_verifications,
)


class UnverifiedCompanyError(Exception):
    """Refuse to ingest data for a CIK nobody has confirmed."""


@dataclass(frozen=True)
class ProcessedPaths:
    facts: Path
    maturities: Path
    issues: Path


def processed_paths(processed_dir: Path, company_id: str) -> ProcessedPaths:
    return ProcessedPaths(
        facts=processed_dir / f"{company_id}_financial_facts.csv",
        maturities=processed_dir / f"{company_id}_debt_maturities.csv",
        issues=processed_dir / f"{company_id}_extraction_issues.txt",
    )


def ingest_company(
    client: SecClient,
    store: RawStore,
    company: Company,
    processed_dir: Path,
    refresh: bool = False,
) -> tuple[RawRecord, ExtractionResult]:
    if company.cik_verification != CikVerification.VERIFIED:
        raise UnverifiedCompanyError(
            f"{company.company_id}: CIK {company.cik} is unverified. Run "
            "scripts/verify_companies.py and update data/reference/airlines.csv first."
        )
    raw = fetch_with_cache(
        client, store, company_facts_url(company.cik), "companyfacts",
        f"CIK{format_cik(company.cik)}", refresh=refresh,
    )
    payload = json.loads(store.read_verified(raw))
    result = extract_company_facts(payload, company)

    paths = processed_paths(processed_dir, company.company_id)
    if result.facts:
        write_records_to_csv(paths.facts, result.facts)
    if result.maturities:
        write_records_to_csv(paths.maturities, result.maturities)
    paths.issues.parent.mkdir(parents=True, exist_ok=True)
    header = [
        f"company: {company.company_id} ({company.name}), CIK {company.cik}",
        f"raw file: {raw.content_path}",
        f"retrieved: {raw.retrieved_at.isoformat()}  sha256: {raw.sha256}",
        f"facts: {len(result.facts)}  maturity entries: {len(result.maturities)}",
        f"issues: {len(result.issues)}",
        "",
    ]
    paths.issues.write_text("\n".join(header + result.issues) + "\n", encoding="utf-8")
    return raw, result


@dataclass
class AnalysisRecords:
    facts: list[FinancialFact]
    maturities: list[DebtMaturityEntry]
    fact_selection: Selection[FinancialFact]
    maturity_selection: Selection[DebtMaturityEntry]
    fact_verification: VerificationReport
    maturity_verification: VerificationReport


def _load_if_exists(path: Path, model: type) -> list:
    return load_records_from_csv(path, model) if path.exists() else []


def prepare_analysis_records(
    company_id: str,
    cutoff: date,
    processed_dir: Path,
    manual_facts_path: Path,
    verification_log_path: Path,
    manual_maturities_path: Path | None = None,
) -> AnalysisRecords:
    """Everything known about one company at `cutoff`, verified and annual.

    Manual files hold figures read from filings by a person, for items that
    Company Facts lacks (e.g. an untagged maturity table). They go through the
    same point-in-time selection as extracted data.
    """
    paths = processed_paths(processed_dir, company_id)
    facts: list[FinancialFact] = _load_if_exists(paths.facts, FinancialFact)
    facts += [f for f in _load_if_exists(manual_facts_path, FinancialFact) if f.company_id == company_id]
    maturities: list[DebtMaturityEntry] = _load_if_exists(paths.maturities, DebtMaturityEntry)
    if manual_maturities_path is not None:
        maturities += [
            m for m in _load_if_exists(manual_maturities_path, DebtMaturityEntry)
            if m.company_id == company_id
        ]
    log: list[VerificationEntry] = _load_if_exists(verification_log_path, VerificationEntry)

    # Verify first (decisions are tied to a specific filing), then select.
    facts, fact_report = apply_fact_verifications(facts, log)
    maturities, maturity_report = apply_maturity_verifications(maturities, log)
    fact_selection = select_facts_as_of(facts, cutoff)
    maturity_selection = select_maturities_as_of(maturities, cutoff)
    return AnalysisRecords(
        facts=annual_periods_only(fact_selection.selected),
        maturities=maturity_selection.selected,
        fact_selection=fact_selection,
        maturity_selection=maturity_selection,
        fact_verification=fact_report,
        maturity_verification=maturity_report,
    )
