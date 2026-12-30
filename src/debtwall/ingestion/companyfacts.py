"""Extract FinancialFacts and debt maturities from an SEC Company Facts payload.

Every observation from every filing is kept (the same value often appears in
several filings). Choosing which one to use for a given date is a separate,
explicit step: see point_in_time.py.

Periods are identified by their start/end dates. The payload's "fy"/"fp"
fields describe the *filing*, not the fact (a FY2023 10-K repeats FY2022
figures with fy=2023), so they are recorded only as notes.
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from debtwall.data_sources.sec_client import filing_index_url
from debtwall.ingestion.xbrl_mapping import DEBT_MATURITY_TAGS, METRIC_TAGS, MetricMapping
from debtwall.models.company import Company
from debtwall.models.debt import BUCKET_ORDER, DebtMaturityEntry
from debtwall.models.financial_fact import (
    METRIC_DEFINITIONS,
    FinancialFact,
    Metric,
    PeriodType,
    Scale,
    ValueStatus,
)
from debtwall.models.provenance import ExtractionMethod, ValidationStatus

TAXONOMY = "us-gaap"
SOURCE_LABEL = "SEC EDGAR Company Facts API"
# Periodic reports only. Facts can also come from registration statements or
# other forms, whose figures are not part of the periodic reporting history.
ACCEPTED_FORMS = frozenset({"10-K", "10-K/A", "10-Q", "10-Q/A"})


@dataclass(frozen=True)
class XbrlObservation:
    tag: str
    value: Decimal
    start: date | None
    end: date
    accession_number: str
    form: str
    filed: date
    fiscal_year: int | None
    fiscal_period: str | None


@dataclass
class ExtractionResult:
    facts: list[FinancialFact] = field(default_factory=list)
    maturities: list[DebtMaturityEntry] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def parse_usd_observations(payload: Mapping[str, Any], tag: str) -> list[XbrlObservation]:
    """All USD observations for one tag from periodic reports."""
    concept = payload.get("facts", {}).get(TAXONOMY, {}).get(tag)
    if not concept:
        return []
    observations = []
    # Only the USD unit: other units (shares, per-share, other currencies)
    # are not amounts we can use without conversion.
    for item in concept.get("units", {}).get("USD", []):
        if item.get("form") not in ACCEPTED_FORMS:
            continue
        observations.append(
            XbrlObservation(
                tag=tag,
                # str() first: Decimal(float) would carry binary noise.
                value=Decimal(str(item["val"])),
                start=date.fromisoformat(item["start"]) if "start" in item else None,
                end=date.fromisoformat(item["end"]),
                accession_number=item["accn"],
                form=item["form"],
                filed=date.fromisoformat(item["filed"]),
                fiscal_year=item.get("fy"),
                fiscal_period=item.get("fp"),
            )
        )
    return observations


def _ranked_observations(payload: Mapping[str, Any], mapping: MetricMapping) -> list[XbrlObservation]:
    """Per period AND filing, keep observations of the highest-ranked accepted tag only.

    Ranking must be done within each filing, never across filings. Otherwise a
    later filing that re-tags an old period (e.g. a 2025 10-K reporting FY2022
    under a newer tag) would knock out the value an earlier filing reported,
    and a point-in-time backtest would lose data that was public at its cutoff.
    """
    by_tag = {tag: parse_usd_observations(payload, tag) for tag in mapping.accepted}
    winner: dict[tuple[date | None, date, str], str] = {}
    for tag in mapping.accepted:
        for obs in by_tag[tag]:
            winner.setdefault((obs.start, obs.end, obs.accession_number), tag)
    return [
        obs
        for tag in mapping.accepted
        for obs in by_tag[tag]
        if winner[(obs.start, obs.end, obs.accession_number)] == tag
    ]


def _component_observations(
    payload: Mapping[str, Any], mapping: MetricMapping, metric: Metric, issues: list[str]
) -> list[XbrlObservation]:
    """Sum component tags reported in the same filing for the same period."""
    grouped: dict[tuple[date | None, date, str], dict[str, XbrlObservation]] = defaultdict(dict)
    for tag in mapping.components:
        for obs in parse_usd_observations(payload, tag):
            grouped[(obs.start, obs.end, obs.accession_number)][tag] = obs

    combined = []
    for (_start, end, accession), parts in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][2])):
        missing = [tag for tag in mapping.components if tag not in parts]
        if missing:
            issues.append(
                f"{metric} at {end} ({accession}): component(s) not reported: {', '.join(missing)}. "
                "Summed the rest; confirm there are none in the filing."
            )
        first = next(iter(parts.values()))
        combined.append(
            XbrlObservation(
                tag="+".join(tag for tag in mapping.components if tag in parts),
                value=sum((p.value for p in parts.values()), Decimal(0)),
                start=first.start,
                end=first.end,
                accession_number=first.accession_number,
                form=first.form,
                filed=first.filed,
                fiscal_year=first.fiscal_year,
                fiscal_period=first.fiscal_period,
            )
        )
    return combined


def _provenance(company: Company, obs: XbrlObservation) -> dict[str, Any]:
    return {
        "cik": company.cik,
        "xbrl_tag": obs.tag,
        "accession_number": obs.accession_number,
        "form_type": obs.form,
        "source_url": filing_index_url(company.cik, obs.accession_number),
        "extraction_method": ExtractionMethod.SEC_COMPANY_FACTS,
        "validation_status": ValidationStatus.UNVERIFIED,
    }


def _extract_metric(
    payload: Mapping[str, Any], company: Company, metric: Metric, result: ExtractionResult
) -> None:
    mapping = METRIC_TAGS[metric]
    period_type = METRIC_DEFINITIONS[metric].period_type

    for tag, reason in mapping.flagged.items():
        if parse_usd_observations(payload, tag) and tag not in mapping.accepted:
            result.issues.append(f"{metric}: flagged tag {tag} is present but not used ({reason})")

    observations = _ranked_observations(payload, mapping)
    if not observations and mapping.components:
        observations = _component_observations(payload, mapping, metric, result.issues)
    if not observations:
        result.issues.append(f"{metric}: no accepted XBRL tag found (needs manual entry or review)")
        return

    for obs in observations:
        is_instant = obs.start is None
        if is_instant != (period_type == PeriodType.INSTANT):
            result.issues.append(
                f"{metric}: {obs.tag} in {obs.accession_number} has the wrong period type; skipped"
            )
            continue
        try:
            fact = FinancialFact(
                company_id=company.company_id,
                company_name=company.name,
                metric=metric,
                period_start=obs.start,
                period_end=obs.end,
                value=obs.value,
                scale=Scale.UNITS,  # XBRL USD values are in whole dollars
                currency="USD",
                status=ValueStatus.REPORTED,
                filing_date=obs.filed,
                source=SOURCE_LABEL,
                notes=f"filing fy={obs.fiscal_year} fp={obs.fiscal_period}",
                **_provenance(company, obs),
            )
        except ValidationError as exc:
            first_error = exc.errors()[0]["msg"]
            result.issues.append(
                f"{metric}: {obs.tag} = {obs.value} in {obs.accession_number} rejected: {first_error}"
            )
            continue
        result.facts.append(fact)


def _extract_maturities(
    payload: Mapping[str, Any], company: Company, result: ExtractionResult
) -> None:
    grouped: dict[tuple[date, str], dict] = defaultdict(dict)
    for bucket, tag in DEBT_MATURITY_TAGS.items():
        for obs in parse_usd_observations(payload, tag):
            if obs.start is None:
                grouped[(obs.end, obs.accession_number)][bucket] = obs

    if not grouped:
        result.issues.append(
            "debt maturities: no maturity tags found; extract the table from the 10-K debt note"
        )
        return

    for (end, accession), by_bucket in sorted(grouped.items()):
        reference = next(iter(by_bucket.values()))
        for bucket in BUCKET_ORDER:
            obs = by_bucket.get(bucket)
            fields: dict[str, Any] = {
                "company_id": company.company_id,
                "as_of_date": end,
                "scale": Scale.UNITS,
                "currency": "USD",
                "filing_date": reference.filed,
                "source": SOURCE_LABEL,
                "bucket": bucket,
                **_provenance(company, obs or reference),
            }
            if obs is None:
                # Other buckets of this table were tagged but this one was
                # not: record it as missing, never as zero.
                fields.update(
                    principal=None,
                    status=ValueStatus.MISSING,
                    xbrl_tag=DEBT_MATURITY_TAGS[bucket],
                    notes="bucket not tagged in this filing",
                )
                result.issues.append(f"debt maturities at {end} ({accession}): {bucket} not tagged")
            else:
                fields.update(principal=obs.value, status=ValueStatus.REPORTED)
            try:
                result.maturities.append(DebtMaturityEntry(**fields))
            except ValidationError as exc:
                result.issues.append(
                    f"debt maturities at {end} ({accession}) {bucket} rejected: "
                    f"{exc.errors()[0]['msg']}"
                )


def extract_company_facts(payload: Mapping[str, Any], company: Company) -> ExtractionResult:
    """Convert a Company Facts payload into validated facts and maturity entries."""
    payload_cik = payload.get("cik")
    if payload_cik is not None and int(payload_cik) != int(company.cik):
        raise ValueError(
            f"payload is for CIK {payload_cik}, but the registry entry is {company.cik}"
        )
    result = ExtractionResult()
    for metric in Metric:
        _extract_metric(payload, company, metric, result)
    _extract_maturities(payload, company, result)
    return result
