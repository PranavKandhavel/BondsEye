"""Provenance: where a value came from and whether a person has checked it.

Shared by financial facts and debt records so every displayed number can be
traced to a filing (CLAUDE.md section 6). All fields are optional for
manually entered data; the SEC extraction pipeline fills them in.
"""

import re
from enum import StrEnum

from pydantic import BaseModel, field_validator

CIK_PATTERN = re.compile(r"^\d{10}$")
# EDGAR accession number: filer-agent CIK (10) - year (2) - sequence (6)
ACCESSION_PATTERN = re.compile(r"^\d{10}-\d{2}-\d{6}$")


class ExtractionMethod(StrEnum):
    MANUAL_ENTRY = "manual_entry"
    SEC_COMPANY_FACTS = "sec_company_facts"


class ValidationStatus(StrEnum):
    # Extracted automatically or entered, not yet checked against the document.
    UNVERIFIED = "unverified"
    # A person confirmed it against the filing.
    VERIFIED = "verified"
    # A person replaced it with the correct figure, with a recorded reason.
    CORRECTED = "corrected"
    # A person decided it must not be used, with a recorded reason.
    REJECTED = "rejected"


class Provenance(BaseModel):
    cik: str | None = None
    xbrl_tag: str | None = None
    accession_number: str | None = None
    form_type: str | None = None
    source_url: str | None = None
    extraction_method: ExtractionMethod = ExtractionMethod.MANUAL_ENTRY
    validation_status: ValidationStatus = ValidationStatus.UNVERIFIED

    @field_validator("cik")
    @classmethod
    def cik_is_ten_digits(cls, value: str | None) -> str | None:
        if value is not None and not CIK_PATTERN.match(value):
            raise ValueError(f"cik must be 10 digits, zero-padded (got {value!r})")
        return value

    @field_validator("accession_number")
    @classmethod
    def accession_format(cls, value: str | None) -> str | None:
        if value is not None and not ACCESSION_PATTERN.match(value):
            raise ValueError(f"accession_number must look like 0001234567-23-000012 (got {value!r})")
        return value
