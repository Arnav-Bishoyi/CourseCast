"""FastAPI routes for the historical UCSD replay."""

import csv
from collections import defaultdict
from datetime import datetime
from typing import Annotated, Literal, Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from backend.forecast_store import (
    FIXTURE_VERSION,
    ForecastExportError,
    ForecastStore,
    load_forecast_store,
    parse_timestamp,
    require_later_ticket,
)
from scripts.map_courses import DEFAULT_MAP, course_key, load_mapping


router = APIRouter(prefix="/replay", tags=["historical replay"])
OffsetTime = Annotated[datetime, BeforeValidator(parse_timestamp)]
Identifier = Annotated[str, Field(pattern=r"\S")]


class ReplayRequest(BaseModel):
    source_term: Identifier
    section_id: Identifier
    origin_at: OffsetTime
    ticket_at: OffsetTime

    @model_validator(mode="after")
    def validate_ticket(self) -> Self:
        require_later_ticket(self.origin_at, self.ticket_at)
        return self


class ReplaySection(BaseModel):
    source_term: str
    section_id: str
    source_course: str
    section_code: str
    uiuc_analog: str | None
    origin_at: datetime
    ticket_times: list[datetime]


class ReplayOptions(BaseModel):
    source: Literal["UCSD"] = "UCSD"
    contains_fixture_predictions: bool
    sections: list[ReplaySection]


class ReplayForecast(BaseModel):
    source: Literal["UCSD"] = "UCSD"
    source_term: str
    section_id: str
    origin_at: datetime
    ticket_at: datetime
    source_course: str | None = None
    section_code: str | None = None
    uiuc_analog: str | None = None
    forecast_status: Literal["available", "unavailable"]
    probability: float | None = Field(default=None, ge=0, le=1)
    model_version: str | None = None


def replay_store() -> ForecastStore:
    try:
        return load_forecast_store()
    except ForecastExportError as error:
        raise HTTPException(status_code=503, detail=f"Historical replay setup error. {error}") from error


def load_uiuc_analogs() -> dict[str, str]:
    try:
        return {source: match[0] for source, match in load_mapping(DEFAULT_MAP).items()}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, csv.Error) as error:
        raise HTTPException(status_code=503, detail=f"Could not load replay course mappings. {error}") from error


@router.get("/options", response_model=ReplayOptions)
def replay_options():
    store = replay_store()
    analogs = load_uiuc_analogs()
    tickets_by_origin: dict[tuple[str, str, datetime], list[datetime]] = defaultdict(list)
    for source_term, section_id, origin_at, ticket_at in store.predictions:
        tickets_by_origin[source_term, section_id, origin_at].append(ticket_at)

    sections = []
    for (source_term, section_id, origin_at), tickets in tickets_by_origin.items():
        section = store.sections[source_term, section_id]
        sections.append(ReplaySection(
            source_term=source_term,
            section_id=section_id,
            source_course=section.source_course,
            section_code=section.section_code,
            uiuc_analog=analogs.get(course_key(section.source_course)),
            origin_at=origin_at,
            ticket_times=sorted(tickets),
        ))
    sections.sort(key=lambda section: (
        section.source_term, section.source_course, section.section_code,
        section.section_id, section.origin_at,
    ))
    return ReplayOptions(
        contains_fixture_predictions=any(
            row.model_version == FIXTURE_VERSION for row in store.predictions.values()
        ),
        sections=sections,
    )


@router.post("/forecast", response_model=ReplayForecast)
def replay_forecast(request: ReplayRequest):
    store = replay_store()
    section_key = (request.source_term, request.section_id)
    section = store.sections.get(section_key)
    prediction = store.predictions.get((*section_key, request.origin_at, request.ticket_at))
    analogs = load_uiuc_analogs()
    return ReplayForecast(
        **request.model_dump(),
        source_course=section.source_course if section else None,
        section_code=section.section_code if section else None,
        uiuc_analog=analogs.get(course_key(section.source_course)) if section else None,
        forecast_status="available" if prediction else "unavailable",
        probability=prediction.probability if prediction else None,
        model_version=prediction.model_version if prediction else None,
    )
