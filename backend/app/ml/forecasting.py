"""Baseline trend forecaster. Swap for a richer model (seasonality, GBMs) later."""
from datetime import timedelta

import numpy as np
import pandas as pd
from sklearn.linear_model import LinearRegression

from app.schemas.analytics import ForecastResponse, SeriesPoint


def linear_trend_forecast(points: list[SeriesPoint], horizon: int) -> ForecastResponse:
    df = (
        pd.DataFrame([p.model_dump() for p in points])
        .assign(date=lambda d: pd.to_datetime(d["date"]))
        .groupby("date", as_index=False)["value"].sum()
        .sort_values("date")
        .reset_index(drop=True)
    )

    origin = df["date"].min()
    X = (df["date"] - origin).dt.days.to_numpy().reshape(-1, 1)
    y = df["value"].to_numpy(dtype=float)

    model = LinearRegression().fit(X, y)

    last_day = int(X[-1, 0])
    future_days = np.arange(last_day + 1, last_day + horizon + 1).reshape(-1, 1)
    preds = np.clip(model.predict(future_days), 0, None)  # marketing metrics are non-negative

    forecast = [
        SeriesPoint(date=(origin + timedelta(days=int(d))).date(), value=round(float(v), 2))
        for d, v in zip(future_days.ravel(), preds)
    ]
    history = [SeriesPoint(date=d.date(), value=float(v)) for d, v in zip(df["date"], df["value"])]

    return ForecastResponse(
        history=history,
        forecast=forecast,
        slope_per_day=round(float(model.coef_[0]), 4),
        r2=round(float(model.score(X, y)), 4),
    )
