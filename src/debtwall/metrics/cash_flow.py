"""Cash flow metrics."""

from decimal import Decimal

from debtwall.metrics.result import (
    MetricResult,
    MetricUnit,
    calculated,
    insufficient_data,
    missing_inputs,
    require_non_negative,
)


def free_cash_flow(
    operating_cash_flow: Decimal | None, capital_expenditure: Decimal | None
) -> MetricResult:
    """Simplified FCF = cash flow from operations - capital expenditure.

    Uses the cash flow statement's "net cash from operating activities" and
    "capital expenditure" (cash paid for property and equipment). Capex is a
    positive magnitude under our sign convention.
    """
    name, unit = "free_cash_flow", MetricUnit.USD_MILLIONS
    formula = "operating cash flow - capital expenditure"
    inputs = {"operating_cash_flow": operating_cash_flow, "capital_expenditure": capital_expenditure}
    if missing_inputs(inputs):
        # Never assume missing capex is zero: that would overstate FCF.
        return insufficient_data(name, unit, formula, inputs)
    assert operating_cash_flow is not None and capital_expenditure is not None
    require_non_negative(capital_expenditure=capital_expenditure)
    value = operating_cash_flow - capital_expenditure
    warnings = ("negative free cash flow: operations did not fund capex",) if value < 0 else ()
    return calculated(name, value, unit, formula, inputs, warnings=warnings)
