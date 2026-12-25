"""Free cash flow and maturity concentration: hand-calculated expectations."""

from decimal import Decimal as D

import pytest

from debtwall.metrics.cash_flow import free_cash_flow
from debtwall.metrics.maturity import near_term_maturity_share, peak_year_share
from debtwall.metrics.result import MetricStatus
from debtwall.models.debt import MaturityBucket as B

ALPHA = {B.YEAR_1: D(800), B.YEAR_2: D(1100), B.YEAR_3: D(900),
         B.YEAR_4: D(1200), B.YEAR_5: D(1000), B.THEREAFTER: D(2600)}
BETA = {B.YEAR_1: D(1200), B.YEAR_2: D(300), B.YEAR_3: D(600),
        B.YEAR_4: D(200), B.YEAR_5: D(400), B.THEREAFTER: D(350)}


def r1(value: D | None) -> D:
    assert value is not None
    return value.quantize(D("0.1"))


# --- Free cash flow ---


def test_fcf_alpha() -> None:
    # 1,200 - 1,000 = 200
    result = free_cash_flow(D(1200), D(1000))
    assert result.value == D(200)
    assert result.warnings == ()


def test_fcf_missing_capex_is_insufficient_not_150() -> None:
    # Beta: treating missing capex as zero would wrongly report 150.
    result = free_cash_flow(D(150), None)
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert result.value is None
    assert "capital_expenditure" in result.explanation


def test_negative_fcf_warns() -> None:
    # 500 - 800 = -300
    result = free_cash_flow(D(500), D(800))
    assert result.value == D(-300)
    assert "did not fund capex" in result.warnings[0]


def test_negative_operating_cash_flow_is_allowed() -> None:
    # -100 - 200 = -300
    assert free_cash_flow(D(-100), D(200)).value == D(-300)


def test_negative_capex_violates_sign_convention() -> None:
    with pytest.raises(ValueError):
        free_cash_flow(D(1200), D(-1000))


# --- Maturity concentration ---


def test_near_term_share_alpha() -> None:
    # 800 / 7,600 x 100 = 10.526 -> 10.5%
    assert r1(near_term_maturity_share(ALPHA).value) == D("10.5")


def test_near_term_share_beta() -> None:
    # 1,200 / 3,050 x 100 = 39.344 -> 39.3%
    assert r1(near_term_maturity_share(BETA).value) == D("39.3")


def test_peak_share_alpha_is_year_4() -> None:
    # 1,200 / 7,600 x 100 = 15.789 -> 15.8%; thereafter (2,600) is excluded
    result = peak_year_share(ALPHA)
    assert r1(result.value) == D("15.8")
    assert result.explanation == "peak in year_4"


def test_peak_share_beta_is_year_1() -> None:
    result = peak_year_share(BETA)
    assert r1(result.value) == D("39.3")
    assert result.explanation == "peak in year_1"


def test_peak_tie_reports_earliest_year() -> None:
    tied = {**ALPHA, B.YEAR_2: D(1200)}  # years 2 and 4 both 1,200
    assert peak_year_share(tied).explanation == "peak in year_2"


def test_concentration_missing_bucket_is_insufficient() -> None:
    assert near_term_maturity_share({**ALPHA, B.THEREAFTER: None}).status == (
        MetricStatus.INSUFFICIENT_DATA
    )


def test_concentration_no_debt_is_not_meaningful() -> None:
    zeros = {bucket: D(0) for bucket in B}
    assert peak_year_share(zeros).status == MetricStatus.NOT_MEANINGFUL


def test_concentration_without_schedule_is_insufficient() -> None:
    assert peak_year_share(None).status == MetricStatus.INSUFFICIENT_DATA
