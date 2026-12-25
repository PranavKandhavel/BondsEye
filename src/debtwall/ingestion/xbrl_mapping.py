"""Which XBRL tags are accepted for each of our metrics, and which are flagged.

This mapping is an analytical decision, not plumbing. Rules:
- `accepted` tags are tried in rank order. For each reporting period the
  highest-ranked tag that has a value wins, so a company that switches tag
  names between years is still covered without mixing two tags in one period.
- `flagged` tags are never used automatically. They usually mean something
  different (e.g. debt *including* finance leases, cash *including* restricted
  cash). If present they are reported for a person to review.
- `components` are summed when no single tag covers the metric (our lease
  liabilities combine operating and finance leases).

All tags are from the US GAAP taxonomy (namespace "us-gaap").
"""

from dataclasses import dataclass, field

from debtwall.models.debt import MaturityBucket
from debtwall.models.financial_fact import Metric


@dataclass(frozen=True)
class MetricMapping:
    accepted: tuple[str, ...] = ()
    flagged: dict[str, str] = field(default_factory=dict)
    components: tuple[str, ...] = ()


INCLUDES_FINANCE_LEASES = "includes finance lease obligations; borrowings must exclude leases"

METRIC_TAGS: dict[Metric, MetricMapping] = {
    Metric.REVENUE: MetricMapping(
        accepted=("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"),
    ),
    Metric.TOTAL_OPERATING_EXPENSES: MetricMapping(
        # CostsAndExpenses (2nd choice) can include non-operating costs for
        # some filers: verify against the income statement when it is used.
        accepted=("OperatingExpenses", "CostsAndExpenses"),
    ),
    Metric.DEPRECIATION_AND_AMORTIZATION: MetricMapping(
        accepted=("DepreciationDepletionAndAmortization", "DepreciationAndAmortization"),
        flagged={"Depreciation": "excludes amortization"},
    ),
    Metric.OPERATING_INCOME: MetricMapping(accepted=("OperatingIncomeLoss",)),
    Metric.INTEREST_EXPENSE: MetricMapping(
        # Tag names changed across taxonomy versions; all three are gross expense.
        accepted=("InterestExpense", "InterestExpenseNonoperating", "InterestExpenseDebt"),
        flagged={
            "InterestPaidNet": "cash interest paid, not interest expense",
            "InterestIncomeExpenseNet": "net of interest income; we use gross interest",
        },
    ),
    Metric.NET_INCOME: MetricMapping(accepted=("NetIncomeLoss",)),
    Metric.CASH_AND_CASH_EQUIVALENTS: MetricMapping(
        accepted=("CashAndCashEquivalentsAtCarryingValue",),
        flagged={
            "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": (
                "includes restricted cash; eligible cash must exclude it"
            ),
        },
    ),
    Metric.RESTRICTED_CASH: MetricMapping(
        accepted=("RestrictedCash", "RestrictedCashAndCashEquivalentsAtCarryingValue"),
        flagged={
            "RestrictedCashCurrent": "current portion only",
            "RestrictedCashNoncurrent": "non-current portion only",
        },
    ),
    Metric.TOTAL_CURRENT_ASSETS: MetricMapping(accepted=("AssetsCurrent",)),
    Metric.TOTAL_ASSETS: MetricMapping(accepted=("Assets",)),
    Metric.SHORT_TERM_BORROWINGS: MetricMapping(
        accepted=("ShortTermBorrowings",),
        flagged={"DebtCurrent": "may combine short-term borrowings with current long-term debt"},
    ),
    Metric.CURRENT_PORTION_LONG_TERM_DEBT: MetricMapping(
        accepted=("LongTermDebtCurrent",),
        flagged={
            "LongTermDebtAndCapitalLeaseObligationsCurrent": INCLUDES_FINANCE_LEASES,
            "DebtCurrent": "may include short-term borrowings",
        },
    ),
    Metric.LONG_TERM_DEBT: MetricMapping(
        accepted=("LongTermDebtNoncurrent",),
        flagged={
            "LongTermDebtAndCapitalLeaseObligations": INCLUDES_FINANCE_LEASES,
            "LongTermDebt": "total including the current portion, not the non-current part",
        },
    ),
    Metric.CURRENT_LEASE_LIABILITIES: MetricMapping(
        components=("OperatingLeaseLiabilityCurrent", "FinanceLeaseLiabilityCurrent"),
    ),
    Metric.NONCURRENT_LEASE_LIABILITIES: MetricMapping(
        components=("OperatingLeaseLiabilityNoncurrent", "FinanceLeaseLiabilityNoncurrent"),
    ),
    Metric.TOTAL_CURRENT_LIABILITIES: MetricMapping(accepted=("LiabilitiesCurrent",)),
    # Many companies do not report a total-liabilities line at all; then this
    # is simply absent (the balance-sheet check reports "not assessed").
    Metric.TOTAL_LIABILITIES: MetricMapping(accepted=("Liabilities",)),
    Metric.TOTAL_EQUITY: MetricMapping(
        accepted=(
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    ),
    Metric.OPERATING_CASH_FLOW: MetricMapping(
        accepted=("NetCashProvidedByUsedInOperatingActivities",),
    ),
    Metric.CAPITAL_EXPENDITURE: MetricMapping(
        # Airlines often split capex (flight equipment, pre-delivery deposits)
        # with custom tags that Company Facts does not carry: verify manually.
        accepted=(
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "PaymentsToAcquireProductiveAssets",
        ),
    ),
}

DEBT_MATURITY_TAGS: dict[MaturityBucket, str] = {
    MaturityBucket.YEAR_1: "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths",
    MaturityBucket.YEAR_2: "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo",
    MaturityBucket.YEAR_3: "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree",
    MaturityBucket.YEAR_4: "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour",
    MaturityBucket.YEAR_5: "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive",
    MaturityBucket.THEREAFTER: "LongTermDebtMaturitiesRepaymentsOfPrincipalAfterYearFive",
}
