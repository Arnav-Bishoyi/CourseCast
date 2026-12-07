"""Serve the chance a section stays open through a Spring ticket."""

import os
from datetime import datetime
from math import exp
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.forecast_store import ROOT
from backend.replay import Identifier, OffsetTime


router = APIRouter(prefix="/scenarios", tags=["spring seat forecasts"])
DEFAULT_MODEL = ROOT / "data" / "live" / "spring_model.json"
CENTRAL = ZoneInfo("America/Chicago")
SPRING_START = datetime(2026, 11, 2, 8, 40, tzinfo=CENTRAL)
SPRING_END = datetime(2027, 2, 1, 23, 59, tzinfo=CENTRAL)
Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class CourseModel(BaseModel):
    fill_rate: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class ScenarioModel(BaseModel):
    model_version: Literal["first-fill-survival-v1"]
    courses: Annotated[dict[str, CourseModel], Field(min_length=1)]


class ScenarioOptions(BaseModel):
    courses: list[str]
    starts_at: datetime
    ends_at: datetime


class ScenarioRequest(BaseModel):
    course: Identifier
    ticket_at: OffsetTime


class ScenarioForecast(BaseModel):
    course: str
    ticket_at: datetime
    probability: Probability
    model_version: str


def load_scenario_model() -> ScenarioModel:
    path = ROOT / Path(os.environ.get("COURSECAST_SCENARIO_MODEL", DEFAULT_MODEL))
    try:
        return ScenarioModel.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise HTTPException(status_code=503, detail=f"Could not load Spring forecast model at {path}: {error}") from error


@router.get("/options", response_model=ScenarioOptions)
def scenario_options() -> ScenarioOptions:
    model = load_scenario_model()
    return ScenarioOptions(courses=sorted(model.courses), starts_at=SPRING_START, ends_at=SPRING_END)


@router.post("/forecast", response_model=ScenarioForecast)
def scenario_forecast(request: ScenarioRequest) -> ScenarioForecast:
    local = request.ticket_at.astimezone(CENTRAL)
    if not SPRING_START <= local <= SPRING_END:
        raise HTTPException(status_code=422, detail="Ticket falls outside the Spring registration window")
    model = load_scenario_model()
    course = model.courses.get(request.course)
    if course is None:
        raise HTTPException(status_code=404, detail="No Spring forecast model for this course")

    progress = (local - SPRING_START) / (SPRING_END - SPRING_START)
    return ScenarioForecast(
        course=request.course, ticket_at=request.ticket_at, probability=exp(-course.fill_rate * progress),
        model_version=model.model_version,
    )
