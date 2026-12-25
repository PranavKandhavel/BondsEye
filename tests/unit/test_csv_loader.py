"""Tests for loading facts from CSV, including the committed sample dataset."""

from decimal import Decimal
from pathlib import Path

import pytest

from debtwall.ingestion.csv_loader import (
    CsvLoadError,
    load_facts_from_csv,
    write_records_to_csv,
)
from debtwall.models.financial_fact import Metric, ValueStatus

SAMPLE_CSV = Path(__file__).parents[2] / "data" / "sample" / "fictional_airlines_fy2025.csv"
# The Phase 1 column set: optional provenance columns are omitted on purpose.
HEADER = (
    "company_id,company_name,metric,period_start,period_end,value,scale,currency,"
    "status,filing_date,source,notes"
)


def test_sample_dataset_loads_completely() -> None:
    facts = load_facts_from_csv(SAMPLE_CSV)
    assert len(facts) == 40  # 20 metrics x 2 airlines
    assert {f.company_id for f in facts} == {"ALPHA", "BETA"}


def test_sample_values_preserved_as_reported() -> None:
    facts = {(f.company_id, f.metric): f for f in load_facts_from_csv(SAMPLE_CSV)}
    assert facts[("ALPHA", Metric.CASH_AND_CASH_EQUIVALENTS)].value == Decimal("1300")
    # Beta reports in thousands; loading must not convert anything.
    assert facts[("BETA", Metric.CURRENT_PORTION_LONG_TERM_DEBT)].value == Decimal("1200000")


def test_sample_zero_and_missing_are_distinct() -> None:
    facts = {(f.company_id, f.metric): f for f in load_facts_from_csv(SAMPLE_CSV)}
    alpha_stb = facts[("ALPHA", Metric.SHORT_TERM_BORROWINGS)]
    beta_capex = facts[("BETA", Metric.CAPITAL_EXPENDITURE)]
    assert alpha_stb.value == Decimal("0") and alpha_stb.status == ValueStatus.REPORTED
    assert beta_capex.value is None and beta_capex.status == ValueStatus.MISSING


def test_all_invalid_rows_are_reported_with_line_numbers(tmp_path: Path) -> None:
    good = "ALPHA,Alpha,cash_and_cash_equivalents,,2025-12-31,1300,millions,USD,reported,2026-02-12,t,"
    bad_sign = "ALPHA,Alpha,long_term_debt,,2025-12-31,-5,millions,USD,reported,2026-02-12,t,"
    bad_value = "ALPHA,Alpha,total_assets,,2025-12-31,\"17,000\",millions,USD,reported,2026-02-12,t,"
    path = tmp_path / "facts.csv"
    path.write_text("\n".join([HEADER, good, bad_sign, bad_value]) + "\n", encoding="utf-8")

    with pytest.raises(CsvLoadError) as excinfo:
        load_facts_from_csv(path)

    errors = excinfo.value.errors
    assert len(errors) == 2
    assert errors[0].startswith("line 3:")
    assert errors[1].startswith("line 4:")


def test_misspelled_column_is_rejected(tmp_path: Path) -> None:
    # A typo such as "valeu" must not silently drop the value column.
    path = tmp_path / "facts.csv"
    path.write_text(HEADER.replace(",value,", ",valeu,") + "\n", encoding="utf-8")
    with pytest.raises(CsvLoadError) as excinfo:
        load_facts_from_csv(path)
    assert "missing columns: value" in str(excinfo.value)
    assert "unexpected columns: valeu" in str(excinfo.value)


def test_write_then_load_round_trips_exactly(tmp_path: Path) -> None:
    facts = load_facts_from_csv(SAMPLE_CSV)
    path = tmp_path / "out" / "facts.csv"
    write_records_to_csv(path, facts)
    assert load_facts_from_csv(path) == facts


def test_writing_no_records_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no records"):
        write_records_to_csv(tmp_path / "empty.csv", [])


def test_missing_column_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "facts.csv"
    path.write_text("company_id,metric\nALPHA,revenue\n", encoding="utf-8")
    with pytest.raises(CsvLoadError, match="missing columns"):
        load_facts_from_csv(path)
