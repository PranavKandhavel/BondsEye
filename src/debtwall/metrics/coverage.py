"""Coverage metrics: can operating earnings carry the cost of debt?"""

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


def interest_coverage(ebit: Decimal | None, interest_expense: Decimal | None) -> MetricResult:
    """EBIT / gross interest expense.

    Covers *interest* only. It says nothing about repaying principal.
    """
    name, unit = "interest_coverage", MetricUnit.TIMES
    formula = "EBIT / gross interest expense"
    inputs = {"ebit": ebit, "interest_expense": interest_expense}
    if missing_inputs(inputs):
        return insufficient_data(name, unit, formula, inputs)
    assert ebit is not None and interest_expense is not None
    require_non_negative(interest_expense=interest_expense)

    if interest_expense == 0:
        return not_meaningful(
            name, unit, formula, inputs, "no interest expense: coverage is undefined"
        )

    warnings: tuple[str, ...] = ()
    if ebit < 0:
        # Still reported: a more negative value is genuinely worse, so the
        # number ranks correctly (unlike negative EBITDA in Debt/EBITDA).
        warnings = ("operating loss: interest is not covered by earnings",)
    elif ebit < interest_expense:
        warnings = ("EBIT is less than interest expense",)
    return calculated(name, ebit / interest_expense, unit, formula, inputs, warnings=warnings)
