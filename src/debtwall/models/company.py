"""Company registry entry: identifiers for one airline we analyse."""

import re
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from debtwall.models.provenance import CIK_PATTERN

FISCAL_YEAR_END_PATTERN = re.compile(r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$")


class CikVerification(StrEnum):
    # Entered by hand (e.g. from memory or a website); not yet confirmed.
    UNVERIFIED = "unverified"
    # Confirmed against the SEC submissions API (entity name and filings).
    VERIFIED = "verified"


class Company(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    company_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    # The CIK is the permanent key. Tickers can change or disappear.
    cik: str
    ticker: str | None = None
    fiscal_year_end: str  # MM-DD, e.g. 12-31
    role: str = Field(min_length=1)  # e.g. case_study, comparator
    cik_verification: CikVerification
    verified_on: date | None = None
    notes: str = ""

    @field_validator("cik")
    @classmethod
    def cik_is_ten_digits(cls, value: str) -> str:
        if not CIK_PATTERN.match(value):
            raise ValueError(f"cik must be 10 digits, zero-padded (got {value!r})")
        return value

    @field_validator("fiscal_year_end")
    @classmethod
    def fiscal_year_end_format(cls, value: str) -> str:
        if not FISCAL_YEAR_END_PATTERN.match(value):
            raise ValueError(f"fiscal_year_end must be MM-DD (got {value!r})")
        return value

    @model_validator(mode="after")
    def verified_needs_date(self) -> "Company":
        if self.cik_verification == CikVerification.VERIFIED and self.verified_on is None:
            raise ValueError("a verified CIK needs verified_on")
        return self
