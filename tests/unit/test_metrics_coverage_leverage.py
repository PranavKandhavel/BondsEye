"""Coverage and leverage metrics: hand-calculated expectations (USD millions)."""

from decimal import Decimal as D

import pytest

from debtwall.metrics.coverage import interest_coverage
from debtwall.metrics.leverage import (
    debt_to_ebitda,
    ebitda,
    lease_adjusted_debt,
    lease_liabilities,
    net_debt,
    net_debt_to_ebitda,
    total_borrowings,
)
from debtwall.metrics.result import MetricStatus


def r2(value: D | None) -> D:
    assert value is not None
    return value.quantize(D("0.01"))


# --- Interest coverage ---


def test_interest_coverage_alpha() -> None:
    # 900 / 300 = 3.0
    result = interest_coverage(D(900), D(300))
    assert result.value == D(3)
    assert result.warnings == ()


def test_interest_coverage_negative_ebit_is_reported_with_warning() -> None:
    # Beta: -50 / 180 = -0.2778 -> -0.28
    result = interest_coverage(D(-50), D(180))
    assert result.status == MetricStatus.CALCULATED
    assert r2(result.value) == D("-0.28")
    assert "operating loss" in result.warnings[0]


def test_interest_coverage_below_one_warns() -> None:
    # 150 / 300 = 0.5
    result = interest_coverage(D(150), D(300))
    assert result.value == D("0.5")
    assert "less than interest" in result.warnings[0]


def test_interest_coverage_zero_interest_is_not_meaningful() -> None:
    result = interest_coverage(D(900), D(0))
    assert result.status == MetricStatus.NOT_MEANINGFUL
    assert result.value is None


def test_interest_coverage_missing_ebit() -> None:
    result = interest_coverage(None, D(300))
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert "ebit" in result.explanation


def test_negative_interest_expense_violates_sign_convention() -> None:
    with pytest.raises(ValueError):
        interest_coverage(D(900), D(-300))


# --- Borrowings, leases, net debt ---


def test_total_borrowings_alpha_with_reported_zero() -> None:
    # 0 + 800 + 6,700 = 7,500 (a reported zero is a real value)
    assert total_borrowings(D(0), D(800), D(6700)).value == D(7500)


def test_total_borrowings_beta() -> None:
    # 100 + 1,200 + 1,800 = 3,100
    assert total_borrowings(D(100), D(1200), D(1800)).value == D(3100)


def test_total_borrowings_missing_component_is_not_a_partial_sum() -> None:
    result = total_borrowings(None, D(800), D(6700))
    assert result.status == MetricStatus.INSUFFICIENT_DATA
    assert result.value is None


def test_lease_liabilities_and_adjusted_debt_alpha() -> None:
    # 300 + 1,800 = 2,100; 7,500 + 2,100 = 9,600
    leases = lease_liabilities(D(300), D(1800))
    assert leases.value == D(2100)
    assert lease_adjusted_debt(D(7500), leases.value).value == D(9600)


def test_net_debt_alpha_and_beta() -> None:
    # 7,500 - 1,300 = 6,200; 3,100 - 400 = 2,700
    assert net_debt(D(7500), D(1300)).value == D(6200)
    assert net_debt(D(3100), D(400)).value == D(2700)


def test_negative_net_debt_is_valid_net_cash() -> None:
    result = net_debt(D(500), D(800))
    assert result.value == D(-300)
    assert "net cash" in result.warnings[0]


# --- EBITDA and leverage ratios ---


def test_ebitda_alpha_and_beta() -> None:
    # 900 + 700 = 1,600; -50 + 250 = 200
    assert ebitda(D(900), D(700)).value == D(1600)
    assert ebitda(D(-50), D(250)).value == D(200)


def test_negative_ebitda_is_calculated_with_warning() -> None:
    result = ebitda(D(-300), D(200))
    assert result.value == D(-100)
    assert "zero or negative" in result.warnings[0]


def test_debt_to_ebitda_alpha() -> None:
    # 7,500 / 1,600 = 4.6875
    assert debt_to_ebitda(D(7500), D(1600)).value == D("4.6875")


def test_debt_to_ebitda_beta() -> None:
    # 3,100 / 200 = 15.5
    assert debt_to_ebitda(D(3100), D(200)).value == D("15.5")


@pytest.mark.parametrize("bad_ebitda", [D(0), D(-100)])
def test_debt_to_ebitda_not_meaningful_when_ebitda_not_positive(bad_ebitda: D) -> None:
    # 3,100 / -100 would be -31x and rank Beta as *less* levered than Alpha.
    result = debt_to_ebitda(D(3100), bad_ebitda)
    assert result.status == MetricStatus.NOT_MEANINGFUL
    assert result.value is None
    assert "misleading" in result.explanation


def test_net_debt_to_ebitda_alpha() -> None:
    # 6,200 / 1,600 = 3.875
    assert net_debt_to_ebitda(D(6200), D(1600)).value == D("3.875")


def test_net_debt_to_ebitda_with_net_cash_warns() -> None:
    result = net_debt_to_ebitda(D(-300), D(1600))
    assert result.status == MetricStatus.CALCULATED
    assert "net cash" in result.warnings[0]


def test_leverage_missing_ebitda_is_insufficient() -> None:
    assert debt_to_ebitda(D(7500), None).status == MetricStatus.INSUFFICIENT_DATA
