"""Shared test fixtures.

`companyfacts_payload` is a small, *synthetic* SEC Company Facts payload for a
fictional company (CIK 0000000001, "Fixture Air"). It reproduces the real
format and its traps: comparatives repeated in later filings, a restatement,
an amendment, a tag switch between years, quarterly and year-to-date flows,
a flagged tag, a non-USD unit, an 8-K fact and an untagged maturity bucket.
"""

from datetime import date
from typing import Any

import pytest

from debtwall.models.company import CikVerification, Company

CIK = "0000000001"
A22 = "0000000001-23-000010"   # FY2022 10-K, filed 2023-02-15
A22A = "0000000001-23-000020"  # FY2022 10-K/A (amendment), filed 2023-04-01
Q323 = "0000000001-23-000055"  # Q3 2023 10-Q, filed 2023-10-30
A23 = "0000000001-24-000008"   # FY2023 10-K, filed 2024-02-14


def obs(val: int, end: str, accn: str, form: str, filed: str, fy: int, fp: str,
        start: str | None = None) -> dict[str, Any]:
    item: dict[str, Any] = {"end": end, "val": val, "accn": accn, "fy": fy, "fp": fp,
                            "form": form, "filed": filed}
    if start is not None:
        item["start"] = start
    return item


def k22(val: int, end: str = "2022-12-31", start: str | None = None) -> dict[str, Any]:
    return obs(val, end, A22, "10-K", "2023-02-15", 2022, "FY", start)


def k23(val: int, end: str = "2023-12-31", start: str | None = None) -> dict[str, Any]:
    return obs(val, end, A23, "10-K", "2024-02-14", 2023, "FY", start)


def usd(*items: dict[str, Any]) -> dict[str, Any]:
    return {"units": {"USD": list(items)}}


FY22 = ("2022-01-01", "2022-12-31")
FY23 = ("2023-01-01", "2023-12-31")


@pytest.fixture
def company() -> Company:
    return Company(
        company_id="FIXTURE", name="Fixture Air", cik=CIK, ticker="FIX",
        fiscal_year_end="12-31", role="test", cik_verification=CikVerification.UNVERIFIED,
    )


@pytest.fixture
def companyfacts_payload() -> dict[str, Any]:
    gaap: dict[str, Any] = {
        "CashAndCashEquivalentsAtCarryingValue": {
            "units": {
                "USD": [
                    k22(1_300_000_000),
                    # Same FY2022 balance repeated as a comparative in the FY2023 10-K
                    k23(1_300_000_000, end="2022-12-31"),
                    obs(900_000_000, "2023-09-30", Q323, "10-Q", "2023-10-30", 2023, "Q3"),
                    k23(1_100_000_000),
                    # An 8-K fact: not a periodic report, must be ignored
                    obs(5, "2023-06-30", "0000000001-23-000040", "8-K", "2023-07-15", 2023, "Q2"),
                ],
                # Non-USD unit: must be ignored
                "EUR": [k22(999)],
            }
        },
        # Flagged: includes restricted cash
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents": usd(k22(1_500_000_000)),
        "OperatingIncomeLoss": usd(
            k22(400_000_000, start=FY22[0], end=FY22[1]),
            # FY2022 restated in the FY2023 10-K
            k23(380_000_000, start=FY22[0], end=FY22[1]),
            k23(-50_000_000, start=FY23[0], end=FY23[1]),
            # Q3 2023: a 3-month quarter and a 9-month year-to-date
            obs(120_000_000, "2023-09-30", Q323, "10-Q", "2023-10-30", 2023, "Q3", "2023-07-01"),
            obs(200_000_000, "2023-09-30", Q323, "10-Q", "2023-10-30", 2023, "Q3", "2023-01-01"),
        ),
        "DepreciationDepletionAndAmortization": usd(k22(100_000_000, start=FY22[0], end=FY22[1])),
        # Tag switch: InterestExpense for 2022, InterestExpenseNonoperating for 2023
        "InterestExpense": usd(k22(150_000_000, start=FY22[0], end=FY22[1])),
        "InterestExpenseNonoperating": usd(
            k23(151_000_000, start=FY22[0], end=FY22[1]),  # lower-ranked for 2022: unused
            k23(160_000_000, start=FY23[0], end=FY23[1]),
        ),
        # A negative capex violates the sign convention: must be reported, not crash
        "PaymentsToAcquirePropertyPlantAndEquipment": usd(
            k22(-1_000, start=FY22[0], end=FY22[1]),
        ),
        "OperatingLeaseLiabilityCurrent": usd(k22(250_000_000), k23(260_000_000)),
        "FinanceLeaseLiabilityCurrent": usd(k22(50_000_000)),  # absent for 2023
        "LongTermDebtCurrent": usd(
            k22(800_000_000),
            obs(820_000_000, "2022-12-31", A22A, "10-K/A", "2023-04-01", 2022, "FY"),
        ),
        "LongTermDebtNoncurrent": usd(k22(6_700_000_000)),
        # Flagged: includes finance leases
        "LongTermDebtAndCapitalLeaseObligationsCurrent": usd(k22(850_000_000)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths": usd(k22(800_000_000)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearTwo": usd(k22(1_100_000_000)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearThree": usd(k22(900_000_000)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFour": usd(k22(1_200_000_000)),
        "LongTermDebtMaturitiesRepaymentsOfPrincipalInYearFive": usd(k22(1_000_000_000)),
        # "AfterYearFive" deliberately not tagged
    }
    return {"cik": 1, "entityName": "Fixture Air", "facts": {"us-gaap": gaap}}


@pytest.fixture
def fixture_dates() -> dict[str, date]:
    return {"fy22": date(2022, 12, 31), "fy23": date(2023, 12, 31)}
