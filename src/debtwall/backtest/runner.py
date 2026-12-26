"""Run a point-in-time backtest and record everything needed to reproduce it.

Guarantees:
1. Look-ahead guard: every record and benchmark used must have been public on
   or before the cutoff. A violation raises LookAheadError; nothing is silently
   dropped at this stage (point-in-time SELECTION happens earlier, in
   ingestion.point_in_time; this is the independent second check).
2. The outcome is structurally unavailable: run_backtest takes no outcome
   argument and this module never imports the outcome module.
3. Reproducibility: a manifest lists every input (with accession number and
   filing date), the SHA-256 of every configuration file, and a fingerprint
   of inputs + results. Re-running with the same inputs gives the same
   fingerprint.
"""

import hashlib
import json
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from debtwall.analysis import CompanyAnalysis, Dataset, MarketInputs, analyse_company
from debtwall.metrics.report import MetricsConfig
from debtwall.models.debt import CreditFacility, DebtInstrument, DebtMaturityEntry, LeaseMaturityEntry
from debtwall.models.financial_fact import FinancialFact
from debtwall.normalization.units import normalize_fact
from debtwall.rates.benchmarks import BenchmarkSelection
from debtwall.rates.scenarios import ScenarioSet
from debtwall.risk.config import RiskConfig

NOT_VALID_WARNING = "ILLUSTRATIVE benchmark used: this is NOT a valid backtest result"


class LookAheadError(Exception):
    """An input was not public at the cutoff date."""


class BacktestSpecError(ValueError):
    """The backtest specification is inconsistent."""


@dataclass(frozen=True)
class BacktestSpec:
    name: str
    company_id: str
    cutoff: date
    period_end: date
    horizon_years: int
    description: str

    def __post_init__(self) -> None:
        if self.period_end > self.cutoff:
            raise BacktestSpecError("period_end is after the cutoff: no filing for it can exist")


def load_backtest_spec(path: Path) -> BacktestSpec:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if "outcome" in data:
        raise BacktestSpecError("the spec must not contain the outcome; keep it in its own file")
    try:
        b = data["backtest"]
        return BacktestSpec(b["name"], b["company_id"], b["cutoff"], b["period_end"],
                            int(b.get("horizon_years", 1)), b.get("description", ""))
    except KeyError as exc:
        raise BacktestSpecError(f"{path.name}: missing {exc}") from exc


@dataclass(frozen=True)
class BacktestInputs:
    facts: tuple[FinancialFact, ...]
    maturities: tuple[DebtMaturityEntry, ...]
    facilities: tuple[CreditFacility, ...] | None  # None = not collected
    instruments: tuple[DebtInstrument, ...] = ()
    lease_maturities: tuple[LeaseMaturityEntry, ...] = ()


@dataclass(frozen=True)
class BacktestResult:
    spec: BacktestSpec
    analysis: CompanyAnalysis
    manifest: dict[str, Any]
    fingerprint: str
    warnings: tuple[str, ...]

    @property
    def is_valid(self) -> bool:
        return NOT_VALID_WARNING not in self.warnings


def check_point_in_time(spec: BacktestSpec, inputs: BacktestInputs,
                        market: MarketInputs) -> list[str]:
    """Raise LookAheadError on any post-cutoff input; return warnings otherwise."""
    late: list[str] = []
    records: list[Any] = [*inputs.facts, *inputs.maturities, *inputs.instruments,
                          *inputs.lease_maturities, *(inputs.facilities or ())]
    for r in records:
        if r.filing_date > spec.cutoff:
            late.append(f"{type(r).__name__} {getattr(r, 'metric', '')}"
                        f"{getattr(r, 'bucket', '')} filed {r.filing_date}")
    warnings: list[str] = []
    for label, sel in (("fixed", market.fixed), ("floating", market.floating)):
        obs = sel.observation
        if obs.observation_date > spec.cutoff:
            late.append(f"{label} benchmark {obs.series_id} observed {obs.observation_date}")
        if obs.is_illustrative:
            warnings.append(NOT_VALID_WARNING)
        elif obs.vintage_start > spec.cutoff:
            warnings.append(f"{obs.series_id} came from a vintage published {obs.vintage_start} "
                            "(after the cutoff); fetch with a vintage date for a strict test")
    if late:
        raise LookAheadError(f"{len(late)} input(s) not public by {spec.cutoff}: "
                             + "; ".join(late[:10]))
    return list(dict.fromkeys(warnings))


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _plain(value: Any) -> Any:
    if isinstance(value, Decimal | date):
        return str(value)
    return value


def _fact_row(f: FinancialFact) -> dict[str, Any]:
    return {k: _plain(getattr(f, k)) for k in (
        "metric", "value", "scale", "currency", "status", "period_start", "period_end",
        "filing_date", "form_type", "accession_number", "xbrl_tag", "extraction_method",
        "validation_status", "source_url")}


def _maturity_row(m: DebtMaturityEntry) -> dict[str, Any]:
    return {k: _plain(getattr(m, k)) for k in (
        "bucket", "principal", "scale", "currency", "status", "as_of_date", "filing_date",
        "form_type", "accession_number", "extraction_method", "validation_status", "source_url")}


def _benchmark_row(sel: BenchmarkSelection) -> dict[str, Any]:
    o = sel.observation
    return {"series_id": o.series_id, "observation_date": str(o.observation_date),
            "value_percent": str(o.value_percent), "vintage_start": str(o.vintage_start),
            "source_url": o.source_url, "illustrative": o.is_illustrative,
            "retrieved_at": None if o.retrieved_at is None else o.retrieved_at.isoformat()}


def _results(a: CompanyAnalysis) -> dict[str, Any]:
    return {
        "label": a.assessment.label.value,
        "summary": a.assessment.summary,
        "priority": a.assessment.priority.value,
        "dimensions": [{"dimension": d.dimension.value, "label": d.label.value,
                        "value": _plain(d.value), "driver": d.driver}
                       for d in a.assessment.dimensions],
        "metrics": {name: {"value": _plain(m.value), "status": m.status.value}
                    for name, m in a.metrics.items()},
        "stress": {name: {"method": s.method, "status": s.status.value,
                          "incremental_interest": _plain(s.incremental_interest),
                          "metrics": {k: {"value": _plain(v.value), "status": v.status.value}
                                      for k, v in s.metrics.items()}}
                   for name, s in a.stress.items()},
    }


def backtest_dataset(spec: BacktestSpec, inputs: BacktestInputs) -> Dataset:
    """The company's point-in-time records as a Dataset for the analysis pipeline."""
    own_facts = [f for f in inputs.facts if f.company_id == spec.company_id]
    if not any(f.period_end == spec.period_end for f in own_facts):
        raise BacktestSpecError(
            f"no {spec.company_id} facts for the period ending {spec.period_end} were public "
            f"by {spec.cutoff}; ingest SEC data and enter manual items first")
    return Dataset(
        name=f"Backtest {spec.name} (information cutoff {spec.cutoff})",
        as_of_date=spec.period_end,
        facts=tuple(normalize_fact(f) for f in own_facts),
        maturities=tuple(inputs.maturities),
        instruments=tuple(inputs.instruments),
        facilities=inputs.facilities,
        lease_maturities=tuple(inputs.lease_maturities),
        is_fictional=False,
        note="Point-in-time inputs selected by filing date.",
    )


def analyse_backtest(spec: BacktestSpec, inputs: BacktestInputs, market: MarketInputs,
                     scenario_set: ScenarioSet, risk_config: RiskConfig) -> CompanyAnalysis:
    """Analysis only (no guard, no manifest): used by sensitivity re-runs."""
    return analyse_company(backtest_dataset(spec, inputs), spec.company_id, market,
                           scenario_set, risk_config,
                           MetricsConfig(horizon_years=spec.horizon_years))


def run_backtest(
    spec: BacktestSpec,
    inputs: BacktestInputs,
    market: MarketInputs,
    scenario_set: ScenarioSet,
    risk_config: RiskConfig,
    config_files: Mapping[str, Path] | None = None,
    code_version: str | None = None,
) -> BacktestResult:
    warnings = check_point_in_time(spec, inputs, market)
    analysis = analyse_backtest(spec, inputs, market, scenario_set, risk_config)
    own_facts = [f for f in inputs.facts if f.company_id == spec.company_id]

    used_facts = [f for f in own_facts if f.period_end == spec.period_end]
    used_maturities = [m for m in inputs.maturities
                       if m.company_id == spec.company_id and m.as_of_date == spec.period_end]
    reproducible: dict[str, Any] = {
        "backtest": {"name": spec.name, "company_id": spec.company_id,
                     "cutoff": str(spec.cutoff), "period_end": str(spec.period_end),
                     "horizon_years": spec.horizon_years},
        "configs": {name: file_sha256(p) for name, p in sorted((config_files or {}).items())},
        "inputs": {
            "facts": sorted((_fact_row(f) for f in used_facts),
                            key=lambda r: (r["metric"], r["period_end"])),
            "maturities": sorted((_maturity_row(m) for m in used_maturities),
                                 key=lambda r: r["bucket"]),
            "facilities": None if inputs.facilities is None else sorted(
                f.facility_id for f in inputs.facilities if f.company_id == spec.company_id),
        },
        "benchmarks": {"fixed": _benchmark_row(market.fixed),
                       "floating": _benchmark_row(market.floating)},
        "results": _results(analysis),
    }
    fingerprint = hashlib.sha256(
        json.dumps(reproducible, sort_keys=True).encode("utf-8")).hexdigest()
    manifest = {**reproducible, "fingerprint": fingerprint, "warnings": warnings,
                "code_version": code_version,
                "valid": NOT_VALID_WARNING not in warnings}
    return BacktestResult(spec, analysis, manifest, fingerprint, tuple(warnings))


def write_manifest(result: BacktestResult, folder: Path) -> tuple[Path, str | None]:
    """Write manifest.json; return its path and the previous fingerprint, if any."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "manifest.json"
    previous = None
    if path.exists():
        previous = json.loads(path.read_text(encoding="utf-8")).get("fingerprint")
    path.write_text(json.dumps(result.manifest, indent=2, sort_keys=True), encoding="utf-8")
    return path, previous


def describe_inputs(inputs: BacktestInputs, spec: BacktestSpec) -> Sequence[str]:
    """Plain-language list of what the model knew at the cutoff."""
    facts = [f for f in inputs.facts
             if f.company_id == spec.company_id and f.period_end == spec.period_end]
    filings = sorted({(f.filing_date, f.form_type or "manual", f.accession_number or "-")
                      for f in facts})
    lines = [f"{len(facts)} financial facts for the period ending {spec.period_end}, from:"]
    lines += [f"  {d} {form} {acc}" for d, form, acc in filings]
    mats = [m for m in inputs.maturities
            if m.company_id == spec.company_id and m.as_of_date == spec.period_end]
    lines.append(f"{len(mats)} debt maturity buckets; credit facilities: "
                 + ("not collected" if inputs.facilities is None
                    else f"{len(inputs.facilities)} record(s)"))
    return lines
