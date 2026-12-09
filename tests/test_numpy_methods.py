"""Tests for the NumPy one-step-ahead forecasters and MASE."""

from __future__ import annotations

import numpy as np
import pytest

from parts_planner import numpy_methods as nm

NAN = np.nan


def test_croston_and_sba_by_hand() -> None:
    """First demand initialises size and interval; later demands smooth them."""
    y = np.array([[0, 0, 3, 0, 2, 0]], dtype=float)
    expected = [NAN, 0.0, 0.0, 1.0, 1.0, 2.9 / 2.9]
    np.testing.assert_allclose(nm.croston(y)[0], expected)
    np.testing.assert_allclose(nm.sba(y)[0], np.array(expected) * 0.95)


def test_tsb_by_hand() -> None:
    """Probability updates every month, size only on demand."""
    y = np.array([[0, 2, 0, 0]], dtype=float)
    np.testing.assert_allclose(nm.tsb(y)[0], [NAN, 0.0, 0.1 * 2, 0.09 * 2])


def test_naive_window_and_ses_by_hand() -> None:
    """Simple baselines on a short series."""
    y = np.array([[2, 4, 0, 6]], dtype=float)
    np.testing.assert_allclose(nm.naive(y)[0], [NAN, 2, 4, 0])
    np.testing.assert_allclose(nm.window_average(y, window=2)[0], [NAN, 2, 3, 2])
    np.testing.assert_allclose(nm.ses(y, alpha=0.5)[0], [NAN, 2, 3, 1.5])


@pytest.mark.parametrize("name", list(nm.METHODS))
def test_constant_series_is_forecast_exactly(name: str) -> None:
    """A constant series is forecast exactly (SBA applies its 1 - alpha/2 debiasing)."""
    y = np.full((1, 15), 5.0)
    factor = 1 - nm.ALPHA / 2 if name == "SBA" else 1.0
    np.testing.assert_allclose(nm.METHODS[name](y)[0, 1:], 5.0 * factor)


@pytest.mark.parametrize("name", list(nm.METHODS))
def test_vectorised_rows_are_independent_and_respect_launch(name: str) -> None:
    """Rows give the same forecasts alone or stacked; NaN until a series starts."""
    rng = np.random.default_rng(3)
    a = (rng.random(20) < 0.4) * rng.integers(1, 5, 20).astype(float)
    b = np.concatenate([[NAN] * 6, a[:14]])
    fn = nm.METHODS[name]
    stacked = fn(np.vstack([a, b]))
    np.testing.assert_allclose(stacked[0], fn(a[None, :])[0])
    np.testing.assert_allclose(stacked[1], fn(b[None, :])[0])
    assert np.isnan(stacked[1, :7]).all()


def test_mase_eligibility_and_perfect_forecast() -> None:
    """Perfect forecasts score 0; short or flat training histories get NaN."""
    rng = np.random.default_rng(0)
    y = rng.integers(0, 4, (3, 30)).astype(float)
    y[1, :] = 1.0  # zero naive scale
    y[2, :20] = NAN  # 6 training months < min_train
    scores = nm.mase_last_months(y, y.copy(), n_test=12, min_train=12)
    assert scores[0] == pytest.approx(0.0)
    assert np.isnan(scores[1:]).all()
