"""One-step-ahead forecasters in plain NumPy, vectorised across series.

Used to compare method rankings on real and synthetic data, and reusable in the stlite app
(Pyodide has no numba, so statsforecast is not available there). Smoothing parameters are
fixed, not fitted, so evaluating the last months is an honest rolling-origin test.

Every function takes Y with shape (n_series, n_months), NaN before a series starts, and
returns F of the same shape where F[:, t] is the forecast for month t made with Y[:, :t]
(NaN where no month has been observed yet).
"""

from __future__ import annotations

import warnings
from collections.abc import Callable

import numpy as np

ALPHA = 0.1
BETA = 0.1
WINDOW = 12


def _empty(y: np.ndarray) -> np.ndarray:
    return np.full(y.shape, np.nan)


def naive(y: np.ndarray) -> np.ndarray:
    """Last observed value."""
    f, last = _empty(y), np.full(y.shape[0], np.nan)
    for t in range(y.shape[1]):
        f[:, t] = last
        obs = ~np.isnan(y[:, t])
        last[obs] = y[obs, t]
    return f


def window_average(y: np.ndarray, window: int = WINDOW) -> np.ndarray:
    """Mean of the last `window` observed values (fewer while history is shorter)."""
    f = _empty(y)
    filled = np.nan_to_num(y)
    observed = (~np.isnan(y)).astype(float)
    csum = np.concatenate([np.zeros((y.shape[0], 1)), np.cumsum(filled, axis=1)], axis=1)
    ccount = np.concatenate([np.zeros((y.shape[0], 1)), np.cumsum(observed, axis=1)], axis=1)
    for t in range(1, y.shape[1]):
        lo = max(0, t - window)
        total, count = csum[:, t] - csum[:, lo], ccount[:, t] - ccount[:, lo]
        with np.errstate(invalid="ignore", divide="ignore"):
            f[:, t] = np.where(count > 0, total / count, np.nan)
    return f


def ses(y: np.ndarray, alpha: float = ALPHA) -> np.ndarray:
    """Simple exponential smoothing, initialised at the first observed value."""
    f, level = _empty(y), np.full(y.shape[0], np.nan)
    for t in range(y.shape[1]):
        f[:, t] = level
        obs = ~np.isnan(y[:, t])
        new = np.isnan(level) & obs
        level[new] = y[new, t]
        upd = obs & ~new
        level[upd] += alpha * (y[upd, t] - level[upd])
    return f


def _croston_family(y: np.ndarray, alpha: float, debias: float) -> np.ndarray:
    """Croston recursion on sizes (z) and intervals (x); forecast debias * z / x."""
    n = y.shape[0]
    f = _empty(y)
    z, x = np.full(n, np.nan), np.full(n, np.nan)
    since = np.zeros(n)  # observed months since the last demand (or since the start)
    started = np.zeros(n, dtype=bool)
    for t in range(y.shape[1]):
        with np.errstate(invalid="ignore"):
            f[started, t] = np.where(np.isnan(z[started]), 0.0, debias * z[started] / x[started])
        obs = ~np.isnan(y[:, t])
        started |= obs
        since[obs] += 1
        dem = obs & (np.nan_to_num(y[:, t]) > 0)
        first = dem & np.isnan(z)
        z[first], x[first] = y[first, t], since[first]
        upd = dem & ~first
        z[upd] += alpha * (y[upd, t] - z[upd])
        x[upd] += alpha * (since[upd] - x[upd])
        since[dem] = 0
    return f


def croston(y: np.ndarray, alpha: float = ALPHA) -> np.ndarray:
    """Croston's method (classic, biased)."""
    return _croston_family(y, alpha, debias=1.0)


def sba(y: np.ndarray, alpha: float = ALPHA) -> np.ndarray:
    """Syntetos-Boylan approximation: Croston times (1 - alpha / 2)."""
    return _croston_family(y, alpha, debias=1 - alpha / 2)


def tsb(y: np.ndarray, alpha: float = ALPHA, beta: float = BETA) -> np.ndarray:
    """Teunter-Syntetos-Babai: demand probability updated every month, size on demand."""
    n = y.shape[0]
    f = _empty(y)
    prob, size = np.full(n, np.nan), np.full(n, np.nan)
    for t in range(y.shape[1]):
        f[:, t] = np.where(np.isnan(prob), np.nan, np.nan_to_num(prob) * np.nan_to_num(size))
        obs = ~np.isnan(y[:, t])
        occurred = (np.nan_to_num(y[:, t]) > 0).astype(float)
        new = np.isnan(prob) & obs
        prob[new] = occurred[new]
        upd = obs & ~new
        prob[upd] += beta * (occurred[upd] - prob[upd])
        dem = obs & (occurred > 0)
        first = dem & np.isnan(size)
        size[first] = y[first, t]
        later = dem & ~first
        size[later] += alpha * (y[later, t] - size[later])
    return f


METHODS: dict[str, Callable[[np.ndarray], np.ndarray]] = {
    "Naive": naive,
    "WindowAverage(12)": window_average,
    "SES": ses,
    "Croston": croston,
    "SBA": sba,
    "TSB": tsb,
}


def mase_last_months(
    y: np.ndarray, f: np.ndarray, n_test: int = 12, min_train: int = 12
) -> np.ndarray:
    """MASE per series over the last n_test months (one-step-ahead forecasts).

    The scale is the in-sample mean absolute first difference before the test window.
    Series with fewer than min_train observed training months or a zero scale get NaN.
    """
    train, test, f_test = y[:, :-n_test], y[:, -n_test:], f[:, -n_test:]
    with warnings.catch_warnings(), np.errstate(invalid="ignore"):
        warnings.simplefilter("ignore", RuntimeWarning)  # all-NaN rows -> NaN
        scale = np.nanmean(np.abs(np.diff(train, axis=1)), axis=1)
        mae = np.nanmean(np.abs(test - f_test), axis=1)
    ok = (np.sum(~np.isnan(train), axis=1) >= min_train) & (scale > 0)
    return np.where(ok, mae / np.where(ok, scale, 1.0), np.nan)
