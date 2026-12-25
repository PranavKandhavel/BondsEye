"""Leverage metrics: how large is the debt relative to the business?

Borrowings and lease liabilities are kept separate (CLAUDE.md section 5).
A lease-adjusted leverage *ratio* is deliberately not provided: operating
lease cost is already deducted in EBITDA, so dividing (debt + leases) by
EBITDA would double-count. That ratio needs EBITDAR, which we do not collect.
"""

from decimal import Decimal

from debtwall.metrics.result import (
    MetricResult,
    MetricUnit,
    calculated,
    insufficient_data,
    missing_inputs,
    not_meaningful,
    require_non_negative,
)


def total_borrowings(
    short_term_borrowings: Decimal | None,
    current_portion_long_term_debt: Decimal | None,
    long_term_debt: Decimal | None,
) -> MetricResult:
    """All borrowings at carrying amount. Leases excluded.

    If any component is missing the total is insufficient data: a partial sum
    would understate debt.
    """
    name, unit = "total_borrowings", MetricUnit.USD_MILLIONS
    formula = "short-term borrowings + current portion of long-term debt + long-term debt"
    inputs = {
        "short_term_borrowings": short_term_borrowings,
        "current_portion_long_term_debt": current_portion_long_term_debt,
        "long_term_debt": long_term_debt,
    }
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    require_non_negative(**inputs)
    total = sum((v for v in inputs.values() if v is not None), Decimal(0))
    return calculated(name, total, unit, formula, inputs)


def lease_liabilities(
    current_lease_liabilities: Decimal | None, noncurrent_lease_liabilities: Decimal | None
) -> MetricResult:
    name, unit = "lease_liabilities", MetricUnit.USD_MILLIONS
    formula = "current lease liabilities + non-current lease liabilities"
    inputs = {
        "current_lease_liabilities": current_lease_liabilities,
        "noncurrent_lease_liabilities": noncurrent_lease_liabilities,
    }
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert current_lease_liabilities is not None and noncurrent_lease_liabilities is not None
    require_non_negative(**inputs)
    return calculated(
        name, current_lease_liabilities + noncurrent_lease_liabilities, unit, formula, inputs
    )


def lease_adjusted_debt(
    borrowings: Decimal | None, leases: Decimal | None
) -> MetricResult:
    """The broader 'debt plus leases' view, shown alongside, never instead of, borrowings."""
    name, unit = "lease_adjusted_debt", MetricUnit.USD_MILLIONS
    formula = "total borrowings + lease liabilities"
    inputs = {"total_borrowings": borrowings, "lease_liabilities": leases}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert borrowings is not None and leases is not None
    return calculated(name, borrowings + leases, unit, formula, inputs)


def net_debt(borrowings: Decimal | None, eligible_cash_value: Decimal | None) -> MetricResult:
    """Total borrowings - eligible cash. Negative means a net cash position."""
    name, unit = "net_debt", MetricUnit.USD_MILLIONS
    formula = "total borrowings - eligible cash"
    inputs = {"total_borrowings": borrowings, "eligible_cash": eligible_cash_value}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert borrowings is not None and eligible_cash_value is not None
    value = borrowings - eligible_cash_value
    warnings = ("net cash position: eligible cash exceeds borrowings",) if value < 0 else ()
    return calculated(name, value, unit, formula, inputs, warnings=warnings)


def ebitda(ebit: Decimal | None, depreciation_and_amortization: Decimal | None) -> MetricResult:
    """EBIT + D&A. Not cash flow: ignores capex, interest, tax and working capital."""
    name, unit = "ebitda", MetricUnit.USD_MILLIONS
    formula = "EBIT + depreciation and amortization"
    inputs = {"ebit": ebit, "depreciation_and_amortization": depreciation_and_amortization}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert ebit is not None and depreciation_and_amortization is not None
    require_non_negative(depreciation_and_amortization=depreciation_and_amortization)
    value = ebit + depreciation_and_amortization
    warnings = ("EBITDA is zero or negative",) if value <= 0 else ()
    return calculated(name, value, unit, formula, inputs, warnings=warnings)


def _leverage_ratio(
    name: str, debt_name: str, debt: Decimal | None, ebitda_value: Decimal | None
) -> MetricResult:
    unit = MetricUnit.TIMES
    formula = f"{debt_name} / EBITDA"
    inputs = {debt_name: debt, "ebitda": ebitda_value}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert debt is not None and ebitda_value is not None
    if ebitda_value <= 0:
        # A negative ratio would rank a loss-making company as *less* levered
        # than a profitable one, so no number is reported.
        return not_meaningful(
            name, unit, formula, inputs, "EBITDA is zero or negative: ratio would be misleading"
        )
    warnings = ("net cash position",) if debt < 0 else ()
    return calculated(name, debt / ebitda_value, unit, formula, inputs, warnings=warnings)


def debt_to_ebitda(borrowings: Decimal | None, ebitda_value: Decimal | None) -> MetricResult:
    return _leverage_ratio("debt_to_ebitda", "total_borrowings", borrowings, ebitda_value)


def net_debt_to_ebitda(net_debt_value: Decimal | None, ebitda_value: Decimal | None) -> MetricResult:
    return _leverage_ratio("net_debt_to_ebitda", "net_debt", net_debt_value, ebitda_value)
