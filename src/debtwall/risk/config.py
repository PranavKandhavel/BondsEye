"""Load and validate the screening thresholds in config/risk_thresholds.toml."""

import tomllib
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

DEFAULT_RISK_FILE = Path(__file__).parents[3] / "config" / "risk_thresholds.toml"


class RiskConfigError(ValueError):
    """The threshold configuration is incomplete or inconsistent."""


@dataclass(frozen=True)
class LowerIsWorse:
    """Thresholds for a measure where lower values are worse (e.g. coverage)."""

    at_risk_below: Decimal | None
    watch_below: Decimal | None
    rationale: str

    def __post_init__(self) -> None:
        if (self.at_risk_below is not None and self.watch_below is not None
                and self.at_risk_below > self.watch_below):
            raise RiskConfigError("at_risk_below must not be above watch_below")
        if not self.rationale.strip():
            raise RiskConfigError("every threshold needs a rationale")


@dataclass(frozen=True)
class HigherIsWorse:
    """Thresholds for a measure where higher values are worse (e.g. leverage)."""

    at_risk_above: Decimal | None
    watch_above: Decimal | None
    rationale: str

    def __post_init__(self) -> None:
        if (self.at_risk_above is not None and self.watch_above is not None
                and self.at_risk_above < self.watch_above):
            raise RiskConfigError("at_risk_above must not be below watch_above")
        if not self.rationale.strip():
            raise RiskConfigError("every threshold needs a rationale")


@dataclass(frozen=True)
class RiskConfig:
    liquidity: LowerIsWorse
    stressed_coverage: LowerIsWorse
    stressed_coverage_scenario: str
    leverage: HigherIsWorse
    concentration: HigherIsWorse
    funding_gap: LowerIsWorse
    funding_gap_scenario: str
    minimum_cash_buffer: Decimal
    large_need: Decimal
    large_need_rationale: str


def _dec(table: dict, key: str) -> Decimal | None:
    return None if key not in table else Decimal(str(table[key]))


def load_risk_config(path: Path = DEFAULT_RISK_FILE) -> RiskConfig:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    try:
        liq, cov, lev = data["liquidity"], data["stressed_coverage"], data["leverage"]
        con, gap, need = data["concentration"], data["funding_gap"], data["refinancing_need"]
        config = RiskConfig(
            liquidity=LowerIsWorse(_dec(liq, "at_risk_below"), _dec(liq, "watch_below"),
                                   liq.get("rationale", "")),
            stressed_coverage=LowerIsWorse(_dec(cov, "at_risk_below"), _dec(cov, "watch_below"),
                                           cov.get("rationale", "")),
            stressed_coverage_scenario=cov["scenario"],
            leverage=HigherIsWorse(_dec(lev, "at_risk_above"), _dec(lev, "watch_above"),
                                   lev.get("rationale", "")),
            # Concentration alone may only raise a Watch (documented design choice).
            concentration=HigherIsWorse(None, _dec(con, "watch_above"), con.get("rationale", "")),
            funding_gap=LowerIsWorse(_dec(gap, "at_risk_below"), _dec(gap, "watch_below"),
                                     gap.get("rationale", "")),
            funding_gap_scenario=gap["scenario"],
            minimum_cash_buffer=Decimal(str(gap.get("minimum_cash_buffer_usd_millions", 0))),
            large_need=Decimal(str(need["large_need_usd_millions"])),
            large_need_rationale=need.get("rationale", ""),
        )
    except KeyError as exc:
        raise RiskConfigError(f"{path.name}: missing {exc}") from exc
    if config.minimum_cash_buffer < 0 or config.large_need < 0:
        raise RiskConfigError("buffer and need size must not be negative")
    return config
