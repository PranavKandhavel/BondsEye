"""A person's decision about one extracted value, checked against the filing."""

from datetime import date
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from debtwall.models.debt import MaturityBucket
from debtwall.models.financial_fact import Metric, Scale
from debtwall.models.provenance import ACCESSION_PATTERN


class RecordType(StrEnum):
    FINANCIAL_FACT = "financial_fact"
    DEBT_MATURITY = "debt_maturity"


class VerificationOutcome(StrEnum):
    VERIFIED = "verified"    # the extracted value matches the document
    CORRECTED = "corrected"  # the document shows a different value
    REJECTED = "rejected"    # the value must not be used (e.g. wrong concept)


class VerificationEntry(BaseModel):
    """One row of data/verification/verification_log.csv."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company_id: str = Field(min_length=1)
    record_type: RecordType
    item: str  # a Metric value (financial_fact) or a MaturityBucket value (debt_maturity)
    period_end: date
    accession_number: str
    # Values in the record's own scale (SEC extractions are in whole dollars).
    scale: Scale
    extracted_value: Decimal
    verified_value: Decimal | None = None
    outcome: VerificationOutcome
    # Where in the document the figure was checked, e.g. "10-K p.84, Note 7 Debt".
    document_location: str = Field(min_length=1)
    verified_by: str = Field(min_length=1)
    verified_on: date
    reason: str = ""

    @model_validator(mode="after")
    def check_entry(self) -> "VerificationEntry":
        if not ACCESSION_PATTERN.match(self.accession_number):
            raise ValueError("accession_number must look like 0001234567-23-000012")
        allowed = {m.value for m in Metric} if self.record_type == RecordType.FINANCIAL_FACT else {
            b.value for b in MaturityBucket
        }
        if self.item not in allowed:
            raise ValueError(f"item {self.item!r} is not valid for record_type {self.record_type}")

        if self.outcome == VerificationOutcome.VERIFIED:
            if self.verified_value is not None and self.verified_value != self.extracted_value:
                raise ValueError("verified_value differs from extracted_value: use 'corrected'")
        elif self.outcome == VerificationOutcome.CORRECTED:
            if self.verified_value is None or self.verified_value == self.extracted_value:
                raise ValueError("a correction needs a verified_value different from the extracted one")
            if not self.reason.strip():
                raise ValueError("a correction needs a reason")
        else:  # REJECTED
            if self.verified_value is not None:
                raise ValueError("a rejected value must not have a verified_value")
            if not self.reason.strip():
                raise ValueError("a rejection needs a reason")
        return self
