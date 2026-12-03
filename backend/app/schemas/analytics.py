import datetime as dt

from pydantic import BaseModel, Field


class SeriesPoint(BaseModel):
    date: dt.date
    value: float


class ForecastRequest(BaseModel):
    series: list[SeriesPoint] = Field(min_length=3, description="Historical daily metric values")
    horizon: int = Field(default=7, ge=1, le=90, description="Days to forecast")


class ForecastResponse(BaseModel):
    history: list[SeriesPoint]
    forecast: list[SeriesPoint]
    slope_per_day: float
    r2: float
