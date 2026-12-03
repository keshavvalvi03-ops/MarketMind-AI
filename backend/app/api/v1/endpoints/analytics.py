from fastapi import APIRouter

from app.ml.forecasting import linear_trend_forecast
from app.schemas.analytics import ForecastRequest, ForecastResponse

router = APIRouter()


@router.post("/forecast", response_model=ForecastResponse)
def forecast_metric(payload: ForecastRequest) -> ForecastResponse:
    """Fit a linear trend to a daily metric series and project it forward."""
    return linear_trend_forecast(payload.series, payload.horizon)
