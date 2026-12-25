"""Compute every Phase 3 metric for one company.

Metrics are calculated in dependency order: for example, net debt needs total
borrowings and eligible cash. If an upstream metric could not be calculated,
its value is None and every downstream metric reports insufficient data.
"""

from dataclasses import dataclass

from debtwall.metrics.cash_flow import free_cash_flow
from debtwall.metrics.coverage import interest_coverage
from debtwall.metrics.inputs import CompanyInputs
from debtwall.metrics.leverage import (
    debt_to_ebitda,
    ebitda,
    lease_adjusted_debt,
    lease_liabilities,
    net_debt,
    net_debt_to_ebitda,
    total_borrowings,
)
from debtwall.metrics.liquidity import (
    available_liquidity,
    cash_coverage,
    committed_facility_headroom,
    current_ratio,
    eligible_cash,
    liquidity_coverage,
    maturities_within_horizon,
)
from debtwall.metrics.maturity import near_term_maturity_share, peak_year_share
from debtwall.metrics.result import MetricResult
from debtwall.models.debt import add_years


@dataclass(frozen=True)
class MetricsConfig:
    """Analyst choices that change results. Always reported alongside them."""

    horizon_years: int = 1
    include_facilities_expiring_within_horizon: bool = False


def compute_company_metrics(
    inputs: CompanyInputs, config: MetricsConfig = MetricsConfig()
) -> dict[str, MetricResult]:
    horizon_end = add_years(inputs.as_of_date, config.horizon_years)
    results: list[MetricResult] = []

    # --- Liquidity ---
    cash = eligible_cash(inputs.cash_and_cash_equivalents)
    headroom = committed_facility_headroom(
        inputs.facilities, horizon_end, config.include_facilities_expiring_within_horizon
    )
    liquidity = available_liquidity(cash.value, headroom.value)
    due = maturities_within_horizon(
        inputs.maturity_schedule, inputs.short_term_borrowings, config.horizon_years
    )
    results += [
        cash,
        headroom,
        liquidity,
        due,
        cash_coverage(cash.value, due.value),
        liquidity_coverage(liquidity.value, due.value),
        current_ratio(inputs.total_current_assets, inputs.total_current_liabilities),
    ]

    # --- Coverage ---
    results.append(interest_coverage(inputs.operating_income, inputs.interest_expense))

    # --- Leverage ---
    borrowings = total_borrowings(
        inputs.short_term_borrowings, inputs.current_portion_long_term_debt, inputs.long_term_debt
    )
    leases = lease_liabilities(inputs.current_lease_liabilities, inputs.noncurrent_lease_liabilities)
    net = net_debt(borrowings.value, cash.value)
    earnings = ebitda(inputs.operating_income, inputs.depreciation_and_amortization)
    results += [
        borrowings,
        leases,
        lease_adjusted_debt(borrowings.value, leases.value),
        net,
        earnings,
        debt_to_ebitda(borrowings.value, earnings.value),
        net_debt_to_ebitda(net.value, earnings.value),
    ]

    # --- Cash flow ---
    results.append(free_cash_flow(inputs.operating_cash_flow, inputs.capital_expenditure))

    # --- Maturity concentration ---
    results += [
        near_term_maturity_share(inputs.maturity_schedule),
        peak_year_share(inputs.maturity_schedule),
    ]

    return {result.name: result for result in results}
