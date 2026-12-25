"""Load manually entered records from CSV files.

Every row is validated against a Pydantic model. Invalid rows are not
skipped silently: all problems are collected and reported together, with
line numbers, so a person can correct the source file.
"""

import csv
from collections.abc import Sequence
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from debtwall.models.financial_fact import FinancialFact

ModelT = TypeVar("ModelT", bound=BaseModel)

EXPECTED_COLUMNS: tuple[str, ...] = tuple(FinancialFact.model_fields)


class CsvLoadError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("Invalid CSV data:\n" + "\n".join(errors))


def _describe(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors():
        location = ".".join(str(item) for item in error["loc"]) or "record"
        parts.append(f"{location}: {error['msg']}")
    return "; ".join(parts)


def load_records_from_csv(path: Path, model: type[ModelT]) -> list[ModelT]:
    """Read every row as `model`. Raise CsvLoadError if any row is invalid.

    Every required field must have a column; optional columns (e.g. the
    provenance fields) may be omitted. Unknown columns are rejected, so a typo
    in a column name is caught instead of silently dropping that column.
    """
    fields = model.model_fields
    records: list[ModelT] = []
    errors: list[str] = []

    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        missing = [name for name, info in fields.items() if info.is_required() and name not in header]
        unexpected = [name for name in header if name not in fields]
        if missing or unexpected:
            problems = []
            if missing:
                problems.append(f"missing columns: {', '.join(missing)}")
            if unexpected:
                problems.append(f"unexpected columns: {', '.join(unexpected)}")
            raise CsvLoadError(problems)

        # Line 1 is the header, so data starts on line 2.
        for line_number, row in enumerate(reader, start=2):
            data: dict[str, str | None] = {}
            for name, info in fields.items():
                raw = (row.get(name) or "").strip()
                if raw:
                    data[name] = raw
                elif info.is_required():
                    # An empty cell means "no value" (None), never zero.
                    data[name] = None
                # Otherwise omit it, so the model's default applies (e.g. notes="").
            try:
                records.append(model.model_validate(data))
            except ValidationError as exc:
                errors.append(f"line {line_number}: {_describe(exc)}")

    if errors:
        raise CsvLoadError(errors)
    return records


def load_facts_from_csv(path: Path) -> list[FinancialFact]:
    """Load financial-statement facts (Phase 1 format)."""
    return load_records_from_csv(path, FinancialFact)


def write_records_to_csv(path: Path, records: Sequence[BaseModel]) -> None:
    """Write records with one column per model field (round-trips with the loader).

    Raises ValueError for an empty sequence: an empty file has no header to
    tell a reader what the columns would have been.
    """
    if not records:
        raise ValueError(f"no records to write to {path}")
    columns = list(type(records[0]).model_fields)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        for record in records:
            # mode="json": Decimal -> exact string, date -> ISO, enum -> value.
            row = record.model_dump(mode="json")
            writer.writerow({c: "" if row[c] is None else row[c] for c in columns})
