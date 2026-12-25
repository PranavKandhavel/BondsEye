"""Debt, lease and credit-facility models: what is owed, when, and on what terms.

These records describe obligations *as of a balance sheet date*. They hold
reported facts only; ratios and stress scenarios are calculated elsewhere
(Phases 3 and 6). Borrowings and leases are separate models on purpose:
leases are debt-like but are not borrowings (CLAUDE.md section 5).
"""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import ConfigDict, Field, field_validator, model_validator

from debtwall.models.financial_fact import (
    Scale,
    ValueStatus,
    check_currency_code,
    check_value_matches_status,
)
from debtwall.models.provenance import Provenance


class MaturityBucket(StrEnum):
    """Annual buckets used by 10-K maturity tables (US GAAP, ASC 470).

    Year N covers the 12 months ending N years after the balance sheet date.
    For a 31 Dec 2025 balance sheet, YEAR_1 is calendar 2026.
    """

    YEAR_1 = "year_1"
    YEAR_2 = "year_2"
    YEAR_3 = "year_3"
    YEAR_4 = "year_4"
    YEAR_5 = "year_5"
    THEREAFTER = "thereafter"


BUCKET_ORDER: tuple[MaturityBucket, ...] = tuple(MaturityBucket)


class InstrumentType(StrEnum):
    TERM_LOAN = "term_loan"
    BOND = "bond"
    EQUIPMENT_NOTE = "equipment_note"
    CONVERTIBLE_NOTE = "convertible_note"
    OTHER = "other"


class Security(StrEnum):
    SECURED = "secured"
    UNSECURED = "unsecured"
    # Never guess: if the filing does not say, record UNKNOWN.
    UNKNOWN = "unknown"


class RateType(StrEnum):
    FIXED = "fixed"
    FLOATING = "floating"
    UNKNOWN = "unknown"


class RepaymentType(StrEnum):
    BULLET = "bullet"          # all principal at maturity
    AMORTIZING = "amortizing"  # principal repaid in instalments
    UNKNOWN = "unknown"


class LeaseType(StrEnum):
    OPERATING = "operating"
    FINANCE = "finance"


def add_years(start: date, years: int) -> date:
    """Same day and month, `years` later; 29 Feb falls back to 28 Feb."""
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        return start.replace(year=start.year + years, day=28)


def bucket_for_date(as_of_date: date, payment_date: date) -> MaturityBucket:
    """Return the maturity bucket a payment date falls into.

    Year N is the interval (as_of + N-1 years, as_of + N years].
    """
    if payment_date <= as_of_date:
        raise ValueError("payment date must be after the as-of (balance sheet) date")
    for years, bucket in enumerate(BUCKET_ORDER[:5], start=1):
        if payment_date <= add_years(as_of_date, years):
            return bucket
    return MaturityBucket.THEREAFTER


class DebtRecordBase(Provenance):
    """Fields shared by every debt-related record (plus inherited provenance)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company_id: str = Field(min_length=1)
    # The balance sheet date the record describes (not the filing date).
    as_of_date: date
    # All amounts in one record share this scale and currency.
    scale: Scale
    currency: str
    filing_date: date
    source: str = Field(min_length=1)
    notes: str = ""

    @field_validator("currency")
    @classmethod
    def currency_is_iso_code(cls, value: str) -> str:
        return check_currency_code(value)

    @model_validator(mode="after")
    def filing_not_before_as_of(self) -> "DebtRecordBase":
        if self.filing_date < self.as_of_date:
            raise ValueError("filing_date cannot be before as_of_date")
        return self


class DebtMaturityEntry(DebtRecordBase):
    """One row of a 10-K debt maturity table: principal (face) due in one bucket.

    Face amount, not carrying amount: the balance sheet total is usually a
    little lower because of unamortized discounts and issuance costs.
    """

    bucket: MaturityBucket
    principal: Decimal | None
    status: ValueStatus

    @model_validator(mode="after")
    def check_values(self) -> "DebtMaturityEntry":
        check_value_matches_status(self.principal, self.status)
        if self.principal is not None and self.principal < 0:
            raise ValueError("principal cannot be negative")
        return self


class DebtInstrument(DebtRecordBase):
    """One borrowing (loan, bond, notes) with its terms and repayment schedule.

    Repayments are stored per bucket so instruments can be summed and checked
    against the company's reported maturity table.
    """

    instrument_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    instrument_type: InstrumentType
    security: Security
    rate_type: RateType
    # Rates are in percent: 4.5 means 4.5% per year (not 0.045).
    fixed_rate_percent: Decimal | None = Field(default=None, ge=0, lt=100)
    benchmark: str | None = None  # e.g. "SOFR"
    margin_percent: Decimal | None = Field(default=None, ge=0, lt=100)
    repayment_type: RepaymentType
    maturity_date: date
    principal_outstanding: Decimal = Field(gt=0)  # face amount
    repayment_year_1: Decimal = Field(ge=0)
    repayment_year_2: Decimal = Field(ge=0)
    repayment_year_3: Decimal = Field(ge=0)
    repayment_year_4: Decimal = Field(ge=0)
    repayment_year_5: Decimal = Field(ge=0)
    repayment_thereafter: Decimal = Field(ge=0)

    @property
    def repayments(self) -> dict[MaturityBucket, Decimal]:
        return {
            MaturityBucket.YEAR_1: self.repayment_year_1,
            MaturityBucket.YEAR_2: self.repayment_year_2,
            MaturityBucket.YEAR_3: self.repayment_year_3,
            MaturityBucket.YEAR_4: self.repayment_year_4,
            MaturityBucket.YEAR_5: self.repayment_year_5,
            MaturityBucket.THEREAFTER: self.repayment_thereafter,
        }

    @model_validator(mode="after")
    def check_terms(self) -> "DebtInstrument":
        self._check_rate_structure()
        self._check_schedule()
        return self

    def _check_rate_structure(self) -> None:
        if self.rate_type == RateType.FIXED:
            if self.fixed_rate_percent is None:
                raise ValueError("fixed-rate debt needs fixed_rate_percent")
            if self.benchmark is not None or self.margin_percent is not None:
                raise ValueError("fixed-rate debt must not have a benchmark or margin")
        elif self.rate_type == RateType.FLOATING:
            # Floating rate = benchmark + margin, reset periodically.
            if self.benchmark is None or self.margin_percent is None:
                raise ValueError("floating-rate debt needs both benchmark and margin_percent")
            if self.fixed_rate_percent is not None:
                raise ValueError("floating-rate debt must not have fixed_rate_percent")

    def _check_schedule(self) -> None:
        maturity_bucket = bucket_for_date(self.as_of_date, self.maturity_date)

        total = sum(self.repayments.values(), Decimal(0))
        if total != self.principal_outstanding:
            raise ValueError(
                f"repayments sum to {total} but principal_outstanding is {self.principal_outstanding}"
            )

        paying = [bucket for bucket in BUCKET_ORDER if self.repayments[bucket] > 0]
        if paying[-1] != maturity_bucket:
            raise ValueError(
                f"final repayment is in {paying[-1]} but maturity_date falls in {maturity_bucket}"
            )
        if self.repayment_type == RepaymentType.BULLET and len(paying) != 1:
            raise ValueError("bullet debt must repay all principal in a single bucket")


class LeaseMaturityEntry(DebtRecordBase):
    """Undiscounted future lease payments due in one bucket, for one lease type.

    Undiscounted = the actual cash payments. The balance sheet lease liability
    is their present value, which is smaller (see LeaseLiabilitySummary).
    """

    lease_type: LeaseType
    bucket: MaturityBucket
    undiscounted_payment: Decimal | None
    status: ValueStatus

    @model_validator(mode="after")
    def check_values(self) -> "LeaseMaturityEntry":
        check_value_matches_status(self.undiscounted_payment, self.status)
        if self.undiscounted_payment is not None and self.undiscounted_payment < 0:
            raise ValueError("undiscounted_payment cannot be negative")
        return self


class LeaseLiabilitySummary(DebtRecordBase):
    """The reconciliation line below a lease maturity table.

    Total undiscounted payments - imputed interest = present value (liability).
    """

    lease_type: LeaseType
    imputed_interest: Decimal = Field(ge=0)
    present_value: Decimal = Field(ge=0)


class CreditFacility(DebtRecordBase):
    """A revolving credit line: the bank's promise to lend up to a limit.

    Undrawn *committed* capacity is a potential liquidity source. Available
    capacity is calculated in the metrics layer (Phase 3), not here.
    """

    facility_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    # Only committed facilities oblige the bank to lend (subject to conditions).
    committed: bool
    security: Security
    commitment: Decimal = Field(gt=0)
    drawn: Decimal = Field(ge=0)
    # Letters of credit issued under the facility also use up its capacity.
    letters_of_credit: Decimal = Field(ge=0)
    maturity_date: date

    @model_validator(mode="after")
    def check_usage(self) -> "CreditFacility":
        if self.drawn + self.letters_of_credit > self.commitment:
            raise ValueError(
                f"drawn ({self.drawn}) + letters of credit ({self.letters_of_credit}) "
                f"exceed commitment ({self.commitment})"
            )
        if self.maturity_date <= self.as_of_date:
            raise ValueError("an expired facility cannot provide liquidity at as_of_date")
        return self
