"""Company note and display formatting tests."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from debtwall.analysis import analyse_all, illustrative_market_inputs, load_sample_dataset
from debtwall.metrics.result import MetricUnit, calculated, insufficient_data
from debtwall.rates.scenarios import load_scenario_set
from debtwall.reporting.company_note import render_company_note
from debtwall.reporting.formatting import badge_text, metric_value, money
from debtwall.risk.config import load_risk_config
from debtwall.risk.rules import RiskLabel

T = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture(scope="module")
def notes() -> dict[str, str]:
    ds, ss = load_sample_dataset(), load_scenario_set()
    market = illustrative_market_inputs(ss, ds.as_of_date, Decimal("3.80"), Decimal("4.30"))
    return {a.company_id: render_company_note(a, T) for a in analyse_all(ds, market, ss,
                                                                          load_risk_config())}


def test_note_shows_label_drivers_disclaimer_and_as_of(notes) -> None:
    beta = notes["BETA"]
    assert "✕ At risk" in beta and "Credit review first" in beta
    assert "Operating loss" in beta
    assert "Not a credit rating" in beta
    assert "Data as of 2025-12-31" in beta


def test_note_labels_fictional_and_illustrative_inputs(notes) -> None:
    alpha = notes["ALPHA"]
    assert "Fictional data" in alpha
    assert "ILLUSTRATIVE" in alpha
    assert "analyst assumptions" in alpha


def test_note_never_prints_python_none(notes) -> None:
    for html in notes.values():
        assert "None" not in html


def test_missing_values_display_as_status_not_zero() -> None:
    assert money(None) == "—"
    missing = insufficient_data("x", MetricUnit.TIMES, "f", {"a": None})
    assert metric_value(missing) == "insufficient data"
    assert metric_value(calculated("x", Decimal("1.625"), MetricUnit.TIMES, "f", {})) == "1.63x"


def test_badge_has_icon_and_words() -> None:
    assert badge_text(RiskLabel.WATCH) == "⚠ Watch"
