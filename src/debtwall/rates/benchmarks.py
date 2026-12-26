"""Which FRED series may serve as a benchmark, and how to pick the value at a date.

A benchmark is a market reference rate that is (nearly) free of company
credit risk: a US Treasury yield for fixed-rate debt, SOFR for floating-rate
debt. It is ONE component of what an airline pays, never the airline's rate.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from debtwall.ingestion.fred_observations import BenchmarkObservation


class RateBasis(StrEnum):
    # Yield to maturity on Treasuries of a fixed tenor: benchmark for fixed-rate debt.
    TREASURY_CONSTANT_MATURITY = "treasury_constant_maturity"
    # Overnight rate that floating-rate loans reset against (plus a margin).
    OVERNIGHT_FLOATING = "overnight_floating"
    # Central-bank policy rate: context only, not a refinancing benchmark.
    POLICY = "policy"
    # Market-wide credit spread index: a reference for spread assumptions.
    CREDIT_SPREAD_INDEX = "credit_spread_index"


@dataclass(frozen=True)
class BenchmarkSeries:
    series_id: str
    title: str
    rate_basis: RateBasis
    tenor_years: int | None  # None for overnight rates and indices
    original_source: str
    represents: str
    does_not_represent: str
    usable_as_refinancing_benchmark: bool


def _treasury(years: int) -> BenchmarkSeries:
    return BenchmarkSeries(
        series_id=f"DGS{years}",
        title=f"Market yield on US Treasury securities at {years}-year constant maturity",
        rate_basis=RateBasis.TREASURY_CONSTANT_MATURITY,
        tenor_years=years,
        original_source="Board of Governors of the Federal Reserve System, H.15 release",
        represents=(
            f"The yield investors demand to lend to the US government for {years} years: "
            "the market price of time, with (almost) no default risk."
        ),
        does_not_represent=(
            "Any company's borrowing rate. It excludes the credit spread (default risk, "
            "liquidity, seniority, collateral) and new-issue fees."
        ),
        usable_as_refinancing_benchmark=True,
    )


BENCHMARK_SERIES: dict[str, BenchmarkSeries] = {
    s.series_id: s
    for s in (
        _treasury(2),
        _treasury(5),
        _treasury(7),
        _treasury(10),
        BenchmarkSeries(
            series_id="SOFR",
            title="Secured Overnight Financing Rate",
            rate_basis=RateBasis.OVERNIGHT_FLOATING,
            tenor_years=None,
            original_source="Federal Reserve Bank of New York",
            represents=(
                "The overnight cost of borrowing cash against Treasury collateral. Most US "
                "floating-rate loans now reset against SOFR (often Term SOFR) plus a margin."
            ),
            does_not_represent=(
                "A term (multi-year) rate or a company rate. Loans usually use 1- or 3-month "
                "Term SOFR, which differs slightly from overnight SOFR."
            ),
            usable_as_refinancing_benchmark=True,
        ),
        BenchmarkSeries(
            series_id="DFF",
            title="Federal funds effective rate",
            rate_basis=RateBasis.POLICY,
            tenor_years=None,
            original_source="Federal Reserve Bank of New York",
            represents="The overnight unsecured rate between banks, steered by Fed policy.",
            does_not_represent=(
                "A benchmark for multi-year corporate debt. Shown for context only."
            ),
            usable_as_refinancing_benchmark=False,
        ),
    )
}

# Market-wide spread indices: references when choosing a spread assumption.
# NOTE: FRED has restricted the history it shows for ICE BofA indices; older
# observations may not be retrievable. Check availability before relying on one.
SPREAD_REFERENCE_SERIES: dict[str, BenchmarkSeries] = {
    s.series_id: s
    for s in (
        BenchmarkSeries(
            series_id=series_id,
            title=f"ICE BofA {label} option-adjusted spread",
            rate_basis=RateBasis.CREDIT_SPREAD_INDEX,
            tenor_years=None,
            original_source="ICE Data Indices, LLC (via FRED)",
            represents=(
                f"The average extra yield over Treasuries on {label} bonds, in percent "
                "(3.50 = 350 basis points)."
            ),
            does_not_represent=(
                "Any one company's spread. An index average hides wide differences between "
                "issuers, sectors and bonds."
            ),
            usable_as_refinancing_benchmark=False,
        )
        for series_id, label in (
            ("BAMLC0A0CM", "US corporate (investment grade) index"),
            ("BAMLH0A0HYM2", "US high yield index"),
            ("BAMLH0A1HYBB", "US high yield BB index"),
            ("BAMLH0A2HYB", "US high yield B index"),
            ("BAMLH0A3HYC", "US high yield CCC and lower index"),
        )
    )
}


class UnknownBenchmarkError(ValueError):
    """The series is not in the registry, or cannot be used this way."""


class BenchmarkUnavailableError(LookupError):
    """No usable observation exists on or before the requested date."""


def get_benchmark_series(series_id: str) -> BenchmarkSeries:
    series = BENCHMARK_SERIES.get(series_id)
    if series is None:
        raise UnknownBenchmarkError(
            f"{series_id} is not a registered benchmark. Registered: {sorted(BENCHMARK_SERIES)}"
        )
    if not series.usable_as_refinancing_benchmark:
        raise UnknownBenchmarkError(f"{series_id} is context only: {series.does_not_represent}")
    return series


@dataclass(frozen=True)
class BenchmarkSelection:
    """The benchmark value used for one analysis date, and why it was chosen."""

    series: BenchmarkSeries
    observation: BenchmarkObservation
    as_of_date: date
    staleness_days: int  # as_of_date minus observation date
    warnings: tuple[str, ...]

    @property
    def value_percent(self) -> Decimal:
        assert self.observation.value_percent is not None
        return self.observation.value_percent


def select_benchmark(
    observations: list[BenchmarkObservation],
    series_id: str,
    as_of_date: date,
    max_staleness_days: int = 7,
) -> BenchmarkSelection:
    """Latest non-missing observation dated on or before `as_of_date`.

    Look-ahead protection: observations dated after `as_of_date` are ignored.
    A value whose vintage began after `as_of_date` (i.e. fetched today
    without a vintage date) is used but flagged, because it may include
    revisions nobody knew about at the time.
    """
    series = get_benchmark_series(series_id)
    candidates = [
        o
        for o in observations
        if o.series_id == series_id
        and o.observation_date <= as_of_date
        and o.value_percent is not None
    ]
    if not candidates:
        raise BenchmarkUnavailableError(f"no {series_id} observation on or before {as_of_date}")
    chosen = max(candidates, key=lambda o: o.observation_date)
    staleness = (as_of_date - chosen.observation_date).days
    if staleness > max_staleness_days:
        # Stale data is not silently accepted: a week-old rate may be far off.
        raise BenchmarkUnavailableError(
            f"latest {series_id} observation ({chosen.observation_date}) is {staleness} days "
            f"before {as_of_date}, more than the allowed {max_staleness_days}"
        )

    warnings: list[str] = []
    if chosen.is_illustrative:
        warnings.append(f"{series_id} value is ILLUSTRATIVE, not retrieved from FRED")
    elif chosen.vintage_start > as_of_date:
        warnings.append(
            f"{series_id} value comes from a vintage published {chosen.vintage_start}, after "
            f"{as_of_date}; for a strict point-in-time result fetch with vintage_date"
        )
    if staleness > 0:
        warnings.append(
            f"latest {series_id} observation is {staleness} day(s) before {as_of_date} "
            "(weekend, holiday or publication lag)"
        )
    return BenchmarkSelection(series, chosen, as_of_date, staleness, tuple(warnings))
