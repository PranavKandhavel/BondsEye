"""Render a one-page company analysis note (HTML) from a CompanyAnalysis.

The note only DISPLAYS results computed in debtwall.analysis. It separates
reported facts, scenario assumptions and scenario outputs, and always shows
the data as-of date, sources and the screening disclaimer.
"""

from datetime import UTC, datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from debtwall.analysis import CompanyAnalysis
from debtwall.models.debt import BUCKET_ORDER
from debtwall.reporting.formatting import (
    LABEL_COLOUR,
    LABEL_TEXT_ON_COLOUR,
    badge_text,
    metric_value,
    money,
    percent,
)

TEMPLATES = Path(__file__).parent / "templates"
BUCKET_TITLES = {
    "year_1": "Year 1", "year_2": "Year 2", "year_3": "Year 3", "year_4": "Year 4",
    "year_5": "Year 5", "thereafter": "After year 5 (all years)",
}
KEY_METRICS = (
    ("available_liquidity", "Available liquidity (USD m)"),
    ("maturities_within_horizon", "Borrowings due within horizon (USD m)"),
    ("liquidity_coverage", "Liquidity coverage of maturities"),
    ("cash_coverage", "Cash coverage of maturities"),
    ("interest_coverage", "Interest coverage (reported, EBIT / gross interest)"),
    ("total_borrowings", "Total borrowings (USD m)"),
    ("lease_liabilities", "Lease liabilities (USD m, shown separately)"),
    ("ebitda", "EBITDA (USD m)"),
    ("debt_to_ebitda", "Borrowings / EBITDA"),
    ("free_cash_flow", "Free cash flow (USD m)"),
    ("peak_year_share", "Peak-year maturity share"),
)


def _environment() -> Environment:
    return Environment(loader=FileSystemLoader(TEMPLATES),
                       autoescape=select_autoescape(["html", "j2"]),
                       trim_blocks=True, lstrip_blocks=True)


def note_context(a: CompanyAnalysis, generated_at: datetime | None = None) -> dict:
    assessment = a.assessment
    schedule_rows = [
        {
            "bucket": BUCKET_TITLES[b.value],
            "debt": money(None if a.debt_schedule is None else a.debt_schedule.get(b)),
            "lease": money(None if a.lease_schedule is None else a.lease_schedule.get(b)),
        }
        for b in BUCKET_ORDER
    ]
    scenario_rows = []
    for name, result in a.stress.items():
        rate = a.scenario_rates[name]
        scenario_rows.append({
            "name": name,
            "rate": (f"{percent(rate.observed_benchmark_percent, 2)} "
                     f"{rate.benchmark_shift_bps:+} bps + {rate.spread_bps} bps = "
                     f"{percent(rate.rate_percent, 2)}"),
            "share": percent(result.assumptions.refinance_share * 100, 0),
            "incremental": money(result.incremental_interest, 1),
            "coverage": metric_value(result.metrics["stressed_interest_coverage"])
            if result.metrics else result.status.replace("_", " "),
            "shortfall": money(result.metrics["ebit_minus_stressed_interest"].value)
            if result.metrics else "—",
            "liquidity_after": money(result.metrics["liquidity_after_repayment"].value)
            if result.metrics else "—",
        })
    base = a.stress[a.sensitivity_scenario]
    warnings = list(dict.fromkeys(base.warnings))
    for name in ("interest_coverage",):
        warnings.extend(a.metrics[name].warnings)
    return {
        "a": a,
        "label": assessment.label,
        "badge": badge_text(assessment.label),
        "badge_bg": LABEL_COLOUR[assessment.label],
        "badge_fg": LABEL_TEXT_ON_COLOUR[assessment.label],
        "dimensions": [
            {"title": d.dimension.value.replace("_", " ").capitalize(),
             "badge": badge_text(d.label), "bg": LABEL_COLOUR[d.label],
             "fg": LABEL_TEXT_ON_COLOUR[d.label], "driver": d.driver,
             "threshold": d.threshold_text}
            for d in assessment.dimensions
        ],
        "metrics": [(title, metric_value(a.metrics[key])) for key, title in KEY_METRICS],
        "schedule_rows": schedule_rows,
        "scenario_rows": scenario_rows,
        "break_even": a.break_even.explanation,
        "warnings": warnings,
        "fixed": a.market.fixed,
        "floating": a.market.floating,
        "generated_at": (generated_at or datetime.now(UTC)).strftime("%Y-%m-%d %H:%M UTC"),
    }


def render_company_note(a: CompanyAnalysis, generated_at: datetime | None = None) -> str:
    return _environment().get_template("company_note.html.j2").render(
        **note_context(a, generated_at))
