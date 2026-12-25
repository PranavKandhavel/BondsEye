"""Normalize facts to USD millions while keeping the original reported value.

Companies report "in thousands" or "in millions". Comparing Beta Air's
1,200,000 (thousands) with Alpha Air's 800 (millions) without conversion
would be a 1,000x error. Every analysis value is therefore converted to
USD millions, and the original value and scale stay attached for audit.
"""

from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from debtwall.models.financial_fact import FinancialFact, Scale

TARGET_CURRENCY = "USD"
ONE_MILLION = Decimal(1_000_000)

SCALE_MULTIPLIERS: dict[Scale, Decimal] = {
    Scale.UNITS: Decimal(1),
    Scale.THOUSANDS: Decimal(1_000),
    Scale.MILLIONS: Decimal(1_000_000),
    Scale.BILLIONS: Decimal(1_000_000_000),
}


class UnsupportedCurrencyError(ValueError):
    """Raised for non-USD facts: converting would need an FX-rate assumption."""


class NormalizedFact(BaseModel):
    """A fact plus its value in USD millions and a record of the conversion."""

    model_config = ConfigDict(frozen=True)

    fact: FinancialFact
    value_usd_millions: Decimal | None
    transformation: str


def to_millions(value: Decimal, scale: Scale) -> Decimal:
    """Convert an amount from its reported scale to millions of the same currency."""
    return value * SCALE_MULTIPLIERS[scale] / ONE_MILLION


def to_usd_millions(value: Decimal, scale: Scale, currency: str) -> Decimal:
    """Convert a USD amount at any reported scale to USD millions.

    Used for debt and lease records, which carry several amounts per record.
    """
    if currency != TARGET_CURRENCY:
        raise UnsupportedCurrencyError(
            f"amount is in {currency}; no FX conversion is implemented, and expressing it in "
            f"{TARGET_CURRENCY} would require an exchange-rate assumption."
        )
    return to_millions(value, scale)


def normalize_fact(fact: FinancialFact) -> NormalizedFact:
    """Return the fact expressed in USD millions.

    A missing or undisclosed value stays None: converting "unknown" into 0
    would make a company look like it has no debt, or no cash.
    """
    if fact.currency != TARGET_CURRENCY:
        raise UnsupportedCurrencyError(
            f"{fact.company_id} {fact.metric} is in {fact.currency}. No FX conversion is "
            f"implemented, and expressing it in {TARGET_CURRENCY} would require an exchange-rate "
            "assumption."
        )

    if fact.value is None:
        return NormalizedFact(
            fact=fact,
            value_usd_millions=None,
            transformation=f"not converted: value is {fact.status}",
        )

    converted = to_millions(fact.value, fact.scale)
    return NormalizedFact(
        fact=fact,
        value_usd_millions=converted,
        transformation=(
            f"{fact.value} USD {fact.scale} x {SCALE_MULTIPLIERS[fact.scale]} / 1,000,000 "
            f"= {converted} USD millions"
        ),
    )
