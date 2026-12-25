"""The FinancialFact model: one reported number plus everything needed to trust it.

A "fact" is a single value such as "Alpha Air cash and cash equivalents at
2025-12-31 = 1,300 USD millions". Storing each number with its own period,
unit, currency, status and source (long format) means no number ever loses
its context, which is also the shape SEC data arrives in (Phase 4).
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import ConfigDict, Field, field_validator, model_validator

from debtwall.models.provenance import Provenance


class Statement(StrEnum):
    INCOME_STATEMENT = "income_statement"
    BALANCE_SHEET = "balance_sheet"
    CASH_FLOW_STATEMENT = "cash_flow_statement"


class PeriodType(StrEnum):
    # A balance sheet value is a snapshot ("stock") at one date.
    INSTANT = "instant"
    # Income and cash flow values accumulate over a period ("flow").
    DURATION = "duration"


class Scale(StrEnum):
    """The scale the source reported in, e.g. "in thousands"."""

    UNITS = "units"
    THOUSANDS = "thousands"
    MILLIONS = "millions"
    BILLIONS = "billions"


class ValueStatus(StrEnum):
    """Why a value is (or is not) present. Never confuse these three cases."""

    # The source reported a number. Zero is a valid reported number.
    REPORTED = "reported"
    # The source does not disclose this item at all.
    NOT_DISCLOSED = "not_disclosed"
    # The item should exist but we do not have it (not collected or extraction failed).
    MISSING = "missing"


class Metric(StrEnum):
    # Income statement
    REVENUE = "revenue"
    TOTAL_OPERATING_EXPENSES = "total_operating_expenses"
    DEPRECIATION_AND_AMORTIZATION = "depreciation_and_amortization"
    OPERATING_INCOME = "operating_income"
    INTEREST_EXPENSE = "interest_expense"
    NET_INCOME = "net_income"
    # Balance sheet
    CASH_AND_CASH_EQUIVALENTS = "cash_and_cash_equivalents"
    RESTRICTED_CASH = "restricted_cash"
    TOTAL_CURRENT_ASSETS = "total_current_assets"
    TOTAL_ASSETS = "total_assets"
    SHORT_TERM_BORROWINGS = "short_term_borrowings"
    CURRENT_PORTION_LONG_TERM_DEBT = "current_portion_long_term_debt"
    LONG_TERM_DEBT = "long_term_debt"
    CURRENT_LEASE_LIABILITIES = "current_lease_liabilities"
    NONCURRENT_LEASE_LIABILITIES = "noncurrent_lease_liabilities"
    TOTAL_CURRENT_LIABILITIES = "total_current_liabilities"
    TOTAL_LIABILITIES = "total_liabilities"
    TOTAL_EQUITY = "total_equity"
    # Cash flow statement
    OPERATING_CASH_FLOW = "operating_cash_flow"
    CAPITAL_EXPENDITURE = "capital_expenditure"


@dataclass(frozen=True)
class MetricDefinition:
    statement: Statement
    period_type: PeriodType
    # Costs and outflows are stored as positive magnitudes (sign convention),
    # so a negative value for them is a data error. Profit, cash flow and
    # equity measures can genuinely be negative.
    can_be_negative: bool
    description: str


_IS, _BS, _CF = Statement.INCOME_STATEMENT, Statement.BALANCE_SHEET, Statement.CASH_FLOW_STATEMENT
_D, _I = PeriodType.DURATION, PeriodType.INSTANT

METRIC_DEFINITIONS: dict[Metric, MetricDefinition] = {
    Metric.REVENUE: MetricDefinition(_IS, _D, False, "Total operating revenue earned in the period."),
    Metric.TOTAL_OPERATING_EXPENSES: MetricDefinition(
        _IS, _D, False, "All operating costs including D&A (positive magnitude)."
    ),
    Metric.DEPRECIATION_AND_AMORTIZATION: MetricDefinition(
        _IS, _D, False, "Non-cash allocation of long-lived asset cost to the period."
    ),
    Metric.OPERATING_INCOME: MetricDefinition(
        _IS, _D, True, "Revenue minus operating expenses (EBIT in this project)."
    ),
    Metric.INTEREST_EXPENSE: MetricDefinition(
        _IS, _D, False, "Gross interest cost of borrowing in the period (positive magnitude)."
    ),
    Metric.NET_INCOME: MetricDefinition(_IS, _D, True, "Profit after interest and tax."),
    Metric.CASH_AND_CASH_EQUIVALENTS: MetricDefinition(
        _BS, _I, False, "Unrestricted cash and highly liquid short-term investments."
    ),
    Metric.RESTRICTED_CASH: MetricDefinition(
        _BS, _I, False, "Cash held but not freely usable (collateral, deposits)."
    ),
    Metric.TOTAL_CURRENT_ASSETS: MetricDefinition(
        _BS, _I, False, "Assets expected to become cash within 12 months."
    ),
    Metric.TOTAL_ASSETS: MetricDefinition(_BS, _I, False, "Everything the company owns."),
    Metric.SHORT_TERM_BORROWINGS: MetricDefinition(
        _BS, _I, False, "Borrowings with original maturity within 12 months (e.g. drawn revolver)."
    ),
    Metric.CURRENT_PORTION_LONG_TERM_DEBT: MetricDefinition(
        _BS, _I, False, "Principal of long-term debt due within the next 12 months."
    ),
    Metric.LONG_TERM_DEBT: MetricDefinition(
        _BS, _I, False, "Principal of long-term debt due after 12 months."
    ),
    Metric.CURRENT_LEASE_LIABILITIES: MetricDefinition(
        _BS, _I, False, "Lease obligations due within 12 months (kept separate from borrowings)."
    ),
    Metric.NONCURRENT_LEASE_LIABILITIES: MetricDefinition(
        _BS, _I, False, "Lease obligations due after 12 months (kept separate from borrowings)."
    ),
    Metric.TOTAL_CURRENT_LIABILITIES: MetricDefinition(
        _BS, _I, False, "Obligations due within 12 months."
    ),
    Metric.TOTAL_LIABILITIES: MetricDefinition(_BS, _I, False, "Everything the company owes."),
    Metric.TOTAL_EQUITY: MetricDefinition(
        _BS, _I, True, "Assets minus liabilities. Can be negative (a shareholders' deficit)."
    ),
    Metric.OPERATING_CASH_FLOW: MetricDefinition(
        _CF, _D, True, "Net cash generated by operating activities."
    ),
    Metric.CAPITAL_EXPENDITURE: MetricDefinition(
        _CF, _D, False, "Cash spent on property and equipment, e.g. aircraft (positive magnitude)."
    ),
}


def check_currency_code(value: str) -> str:
    """Shape check only (ISO 4217 style, e.g. "USD").

    Whether we can *convert* a currency is a normalization question, not a
    validity one.
    """
    if not (len(value) == 3 and value.isalpha() and value.isupper()):
        raise ValueError(f"currency must be a 3-letter uppercase code like 'USD', got {value!r}")
    return value


def check_value_matches_status(value: Decimal | None, status: ValueStatus) -> None:
    """A reported item must have a value; a missing/undisclosed one must not."""
    if status == ValueStatus.REPORTED and value is None:
        raise ValueError("status is 'reported' but no value was given")
    if status != ValueStatus.REPORTED and value is not None:
        raise ValueError(f"status is '{status}' but a value was given; use 'reported'")


class FinancialFact(Provenance):
    """One financial value with its period, unit, currency, status and source.

    Provenance fields (CIK, XBRL tag, accession number, ...) are inherited.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    company_id: str = Field(min_length=1)
    company_name: str = Field(min_length=1)
    metric: Metric
    period_start: date | None = None
    period_end: date
    # Decimal, not float: binary floats cannot represent most decimal amounts
    # exactly (0.1 + 0.2 != 0.3), which matters when summing financial values.
    value: Decimal | None
    scale: Scale
    currency: str
    status: ValueStatus
    filing_date: date
    source: str = Field(min_length=1)
    notes: str = ""

    @field_validator("currency")
    @classmethod
    def currency_is_iso_code(cls, value: str) -> str:
        return check_currency_code(value)

    @property
    def definition(self) -> MetricDefinition:
        return METRIC_DEFINITIONS[self.metric]

    @model_validator(mode="after")
    def check_consistency(self) -> "FinancialFact":
        self._check_value_matches_status()
        self._check_sign()
        self._check_period_shape()
        self._check_filing_after_period()
        return self

    def _check_value_matches_status(self) -> None:
        check_value_matches_status(self.value, self.status)

    def _check_sign(self) -> None:
        if self.value is not None and self.value < 0 and not self.definition.can_be_negative:
            raise ValueError(
                f"{self.metric} is stored as a positive magnitude; got negative value {self.value}"
            )

    def _check_period_shape(self) -> None:
        if self.definition.period_type == PeriodType.INSTANT:
            if self.period_start is not None:
                raise ValueError(
                    f"{self.metric} is a balance sheet (instant) item: give only period_end"
                )
        else:
            if self.period_start is None:
                raise ValueError(f"{self.metric} is a flow (duration) item: period_start is required")
            if self.period_end <= self.period_start:
                raise ValueError("period_end must be after period_start")

    def _check_filing_after_period(self) -> None:
        # Results cannot be published before the period they describe has
        # ended. This date is also what point-in-time backtests filter on.
        if self.filing_date < self.period_end:
            raise ValueError("filing_date cannot be before period_end")
