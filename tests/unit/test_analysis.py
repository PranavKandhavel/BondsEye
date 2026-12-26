"""End-to-end pipeline on the fictional sample: metrics -> rates -> stress -> risk."""

from decimal import Decimal

import pytest

from debtwall.analysis import (
    analyse_all,
    illustrative_market_inputs,
    load_sample_dataset,
    with_scenario_changes,
)
from debtwall.models.debt import MaturityBucket
from debtwall.rates.scenarios import load_scenario_set
from debtwall.risk.assessment import Priority, ranked_review_list
from debtwall.risk.config import load_risk_config
from debtwall.risk.rules import Dimension, RiskLabel

D = Decimal


@pytest.fixture(scope="module")
def results():
    ds, ss, rc = load_sample_dataset(), load_scenario_set(), load_risk_config()
    market = illustrative_market_inputs(ss, ds.as_of_date, D("3.80"), D("4.30"))
    return {r.company_id: r for r in analyse_all(ds, market, ss, rc)}


def test_alpha_is_watch_on_leverage_only(results) -> None:
    a = results["ALPHA"].assessment
    assert a.label == RiskLabel.WATCH
    assert [d.dimension for d in a.flagged] == [Dimension.LEVERAGE]  # 7,500 / 1,600 = 4.69x
    assert a.priority == Priority.DISCUSS_REFINANCING  # 800 due >= 500


def test_beta_is_at_risk_with_four_drivers(results) -> None:
    a = results["BETA"].assessment
    labels = {d.dimension: d.label for d in a.dimensions}
    assert a.label == RiskLabel.AT_RISK
    assert labels[Dimension.LIQUIDITY] == RiskLabel.AT_RISK          # 400 / 1,300 = 0.31x
    assert labels[Dimension.STRESSED_COVERAGE] == RiskLabel.AT_RISK  # EBIT -50
    assert labels[Dimension.LEVERAGE] == RiskLabel.AT_RISK           # 15.5x
    assert labels[Dimension.FUNDING_GAP] == RiskLabel.AT_RISK        # 400 - 600 = -200
    assert labels[Dimension.CONCENTRATION] == RiskLabel.WATCH        # 39.3%
    assert a.priority == Priority.CREDIT_REVIEW_FIRST


def test_review_list_puts_beta_first(results) -> None:
    ranked = ranked_review_list([r.assessment for r in results.values()])
    assert [a.company_id for a in ranked] == ["BETA", "ALPHA"]


def test_lease_schedule_is_separate_from_debt(results) -> None:
    alpha = results["ALPHA"]
    assert alpha.debt_schedule[MaturityBucket.YEAR_1] == D(800)
    assert alpha.lease_schedule is not None
    assert alpha.lease_schedule[MaturityBucket.YEAR_1] != alpha.debt_schedule[MaturityBucket.YEAR_1]


def test_illustrative_benchmark_is_flagged_in_results(results) -> None:
    assert any("ILLUSTRATIVE" in w for w in results["ALPHA"].stress["base"].warnings)


def test_dashboard_scenario_change_flows_through() -> None:
    ds, rc = load_sample_dataset(), load_risk_config()
    ss = with_scenario_changes(load_scenario_set(), "base", spread_bps=D(2000))
    market = illustrative_market_inputs(ss, ds.as_of_date, D("3.80"), D("4.30"))
    alpha = analyse_all(ds, market, ss, rc, company_ids=["ALPHA"])[0]
    # New rate 3.80 + 20.00 = 23.80%; coverage falls below the 2.5x Watch line.
    assert alpha.scenario_rates["base"].rate_percent == D("23.80")
    cov = {d.dimension: d for d in alpha.assessment.dimensions}[Dimension.STRESSED_COVERAGE]
    assert cov.label == RiskLabel.WATCH
    assert "changed by analyst" in ss.scenarios["base"].spread.rationale
