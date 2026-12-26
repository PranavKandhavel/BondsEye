"""Write one-page HTML analysis notes for the fictional sample airlines.

Run from the project root:  python scripts/generate_reports.py
Output: docs/sample_reports/<COMPANY>.html (open in a browser; print to PDF if needed).
Benchmarks are ILLUSTRATIVE hand-entered values, flagged in each note.
"""

from decimal import Decimal
from pathlib import Path

from debtwall.analysis import analyse_all, illustrative_market_inputs, load_sample_dataset
from debtwall.rates.scenarios import load_scenario_set
from debtwall.reporting.company_note import render_company_note
from debtwall.risk.config import load_risk_config

OUT = Path(__file__).parents[1] / "docs" / "sample_reports"


def main() -> None:
    dataset, scenarios, risk = load_sample_dataset(), load_scenario_set(), load_risk_config()
    market = illustrative_market_inputs(scenarios, dataset.as_of_date, Decimal("3.80"),
                                        Decimal("4.30"))
    OUT.mkdir(parents=True, exist_ok=True)
    for analysis in analyse_all(dataset, market, scenarios, risk):
        path = OUT / f"{analysis.company_id}.html"
        path.write_text(render_company_note(analysis), encoding="utf-8")
        print(f"{analysis.company_id}: {analysis.assessment.label.value} -> {path}")


if __name__ == "__main__":
    main()
