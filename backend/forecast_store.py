"""Load the replay export and index predictions by their exact UTC key."""

import csv
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EXPORT = ROOT / "data" / "live" / "forecast_predictions.csv"
FIXTURE_VERSION = "fixture-v1"
EXPORT_COLUMNS = [
    "source_term", "section_id", "source_course", "section_code",
    "origin_at", "ticket_at", "probability", "model_version",
]
OFFSET_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6}0*)?)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3])(?::?[0-5][0-9])?)"
)

SectionKey = tuple[str, str]
ForecastKey = tuple[str, str, datetime, datetime]


class ForecastExportError(ValueError):
    """The configured export is missing, unreadable, or invalid."""


def parse_timestamp(value: object) -> datetime:
    if not isinstance(value, str) or not OFFSET_TIMESTAMP.fullmatch(value):
        raise ValueError("Use an ISO 8601 date and time with a UTC offset, such as Z or -08:00")
    try:
        return datetime.fromisoformat(value.upper()).astimezone(timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError("Invalid date or time") from error


def require_later_ticket(origin_at: datetime, ticket_at: datetime) -> None:
    if ticket_at <= origin_at:
        raise ValueError("ticket_at must be strictly after origin_at")


@dataclass(frozen=True)
class Section:
    source_course: str
    section_code: str


@dataclass(frozen=True)
class Prediction:
    probability: float
    model_version: str


@dataclass
class ForecastStore:
    sections: dict[SectionKey, Section]
    predictions: dict[ForecastKey, Prediction]


def load_forecast_store() -> ForecastStore:
    configured = Path(os.environ.get("COURSECAST_FORECAST_CSV", DEFAULT_EXPORT))
    path = ROOT / configured
    store = ForecastStore(sections={}, predictions={})
    try:
        with path.open(encoding="utf-8-sig", newline="") as export:
            reader = csv.DictReader(export, strict=True)
            if reader.fieldnames != EXPORT_COLUMNS:
                raise ForecastExportError(f"{path}: expected headers {','.join(EXPORT_COLUMNS)}")
            for row in reader:
                try:
                    add_prediction(store, row)
                except ValueError as error:
                    raise ForecastExportError(f"{path}, line {reader.line_num}: {error}") from error
    except FileNotFoundError as error:
        raise ForecastExportError(f"Forecast export is missing at {path}") from error
    except (OSError, UnicodeError, csv.Error) as error:
        raise ForecastExportError(f"Could not read forecast export at {path}: {error}") from error

    if not store.predictions:
        raise ForecastExportError(f"Forecast export contains no predictions at {path}")
    return store


def add_prediction(store: ForecastStore, row: dict[str, str]) -> None:
    if None in row or any(value is None for value in row.values()):
        raise ValueError("Row must have exactly one value for each forecast column")
    for column in ("source_term", "section_id", "source_course", "section_code", "model_version"):
        if not row[column].strip():
            raise ValueError(f"{column} must not be blank")

    origin_at = parse_timestamp(row["origin_at"])
    ticket_at = parse_timestamp(row["ticket_at"])
    require_later_ticket(origin_at, ticket_at)
    try:
        probability = Decimal(row["probability"])
    except InvalidOperation as error:
        raise ValueError("probability must be a finite number from 0 to 1") from error
    if not probability.is_finite() or not 0 <= probability <= 1:
        raise ValueError("probability must be a finite number from 0 to 1")

    section_key = (row["source_term"], row["section_id"])
    key = (*section_key, origin_at, ticket_at)
    if key in store.predictions:
        raise ValueError("Duplicate prediction key")
    section = Section(row["source_course"], row["section_code"])
    if store.sections.setdefault(section_key, section) != section:
        raise ValueError("Inconsistent course or section code for this term and section ID")
    store.predictions[key] = Prediction(float(probability.copy_abs()), row["model_version"])
