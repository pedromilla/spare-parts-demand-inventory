"""Statistical forecasters (statsforecast) and the rolling-origin backtest (`make train`).

Each cutoff fits every model on months up to and including the cutoff only, and forecasts
the next H months. Intervals are added later from pooled out-of-sample residuals
(`evaluation.py`), because per-series conformal intervals need more history than these
51-month series have.
"""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED
from parts_planner.schemas import DEMAND_SCHEMA

log = logging.getLogger(__name__)

H = 3
N_WINDOWS = 18  # 6 interval calibration + 6 method selection + 6 evaluation
BASELINE = "WindowAverage"
TSB_ALPHA = 0.1  # TSB smoothing for demand size and probability (fixed, not tuned)
BACKTEST_FILE = "backtest_raw.parquet"
FUTURE_FILE = "forecast_raw.parquet"


def make_models() -> list:
    """Candidate methods plus the WindowAverage(12) baseline.

    AutoETS is non-seasonal: the seasonal search costs about 6x the compute and the measured
    calendar seasonality of occurrence in Car Parts is weak (0.91-1.06 of the mean).
    """
    from statsforecast.models import (
        ADIDA,
        IMAPA,
        TSB,
        AutoETS,
        CrostonClassic,
        CrostonSBA,
        WindowAverage,
    )

    return [
        CrostonClassic(),
        CrostonSBA(),
        TSB(alpha_d=TSB_ALPHA, alpha_p=TSB_ALPHA),
        ADIDA(),
        IMAPA(),
        AutoETS(season_length=1),
        WindowAverage(window_size=12),
    ]


METHODS = ["CrostonClassic", "CrostonSBA", "TSB", "ADIDA", "IMAPA", "AutoETS", BASELINE]


def to_statsforecast(demand: pd.DataFrame) -> pd.DataFrame:
    """Long demand (sku_id, period, qty) -> statsforecast frame (unique_id, ds, y)."""
    return pd.DataFrame(
        {
            "unique_id": demand["sku_id"].astype(str).to_numpy(),
            "ds": pd.to_datetime(demand["period"] + "-01"),
            "y": demand["qty"].astype(float).to_numpy(),
        }
    ).sort_values(["unique_id", "ds"], ignore_index=True)


def _to_long(wide: pd.DataFrame, cutoff: pd.Series) -> pd.DataFrame:
    """statsforecast output (one column per model) -> long rows per method."""
    ds = pd.DatetimeIndex(wide["ds"])
    cut = pd.DatetimeIndex(cutoff)
    base = pd.DataFrame(
        {
            "sku_id": wide["unique_id"].astype(str).to_numpy(),
            "cutoff": cut.strftime("%Y-%m"),
            "period": ds.strftime("%Y-%m"),
            "h": (ds.year - cut.year) * 12 + (ds.month - cut.month),
            "y": wide["y"].to_numpy() if "y" in wide else np.nan,
        }
    )
    frames = [base.assign(method=m, yhat=np.maximum(wide[m].to_numpy(), 0.0)) for m in METHODS]
    return pd.concat(frames, ignore_index=True)


def backtest(
    demand: pd.DataFrame, h: int = H, n_windows: int = N_WINDOWS, n_jobs: int = 1
) -> pd.DataFrame:
    """Rolling-origin forecasts (step 1 month) for the last n_windows cutoffs.

    Returns one row per SKU, cutoff, horizon and method with the actual `y` and the
    forecast `yhat` (clipped at 0: demand cannot be negative).
    """
    from statsforecast import StatsForecast

    sf = StatsForecast(models=make_models(), freq="MS", n_jobs=n_jobs)
    wide = sf.cross_validation(df=to_statsforecast(demand), h=h, n_windows=n_windows, step_size=1)
    if "unique_id" not in wide:
        wide = wide.reset_index()
    return _to_long(wide, wide["cutoff"])


def forecast_future(demand: pd.DataFrame, h: int = H, n_jobs: int = 1) -> pd.DataFrame:
    """Forecasts for the h months after the last period, fitted on all months."""
    from statsforecast import StatsForecast

    sf = StatsForecast(models=make_models(), freq="MS", n_jobs=n_jobs)
    wide = sf.forecast(df=to_statsforecast(demand), h=h)
    if "unique_id" not in wide:
        wide = wide.reset_index()
    last = pd.Series(pd.Timestamp(demand["period"].max() + "-01"), index=wide.index)
    return _to_long(wide, last)


def run(processed_dir: Path = PROCESSED, n_jobs: int = -1) -> Path:
    """Backtest every method on the real demand and forecast the next months."""
    demand = DEMAND_SCHEMA.validate(pd.read_parquet(processed_dir / "demand.parquet"))
    bt = backtest(demand, n_jobs=n_jobs)
    bt.to_parquet(processed_dir / BACKTEST_FILE, index=False)
    future = forecast_future(demand, n_jobs=n_jobs)
    future.to_parquet(processed_dir / FUTURE_FILE, index=False)
    log.info(
        "wrote %s (%s rows, cutoffs %s to %s) and %s (%s rows)",
        BACKTEST_FILE,
        len(bt),
        bt["cutoff"].min(),
        bt["cutoff"].max(),
        FUTURE_FILE,
        len(future),
    )
    return processed_dir / BACKTEST_FILE
