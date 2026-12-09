"""Tests for per-SKU intermittency statistics."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from parts_planner.intermittency import demand_sizes, series_stats, stats_from_matrix

NAN = np.nan


def test_stats_on_known_series() -> None:
    """ADI uses Croston intervals; CV² uses the sample variance of non-zero sizes."""
    s = stats_from_matrix(np.array([[0, 2, 0, 0, 4, 0]], dtype=float)).iloc[0]
    assert (s.n_periods, s.n_demands) == (6, 2)
    assert s.adi == pytest.approx(2.5)  # intervals 2 and 3
    assert s.zero_share == pytest.approx(4 / 6)
    assert s.mean_size == pytest.approx(3.0)
    assert s.cv2 == pytest.approx(2.0 / 9.0)


def test_leading_nan_months_are_not_counted() -> None:
    """A SKU launched later is measured from its first observed month."""
    s = stats_from_matrix(np.array([[NAN, NAN, 0, 3, 3]])).iloc[0]
    assert (s.n_periods, s.n_demands) == (3, 2)
    assert s.adi == pytest.approx(1.5)
    assert s.cv2 == pytest.approx(0.0)


def test_undefined_statistics_are_nan() -> None:
    """CV² needs two demands; ADI needs one."""
    s = stats_from_matrix(np.array([[0, 5, 0], [0, 0, 0]], dtype=float))
    assert np.isnan(s.loc[0, "cv2"]) and s.loc[0, "adi"] == pytest.approx(2.0)
    assert np.isnan(s.loc[1, "adi"]) and s.loc[1, "zero_share"] == 1.0


def test_series_stats_and_sizes_from_long_table() -> None:
    """Long tables are pivoted per SKU; sizes pool the non-zero quantities."""
    demand = pd.DataFrame(
        {
            "sku_id": ["B", "B", "A", "A", "A"],
            "period": ["2001-02", "2001-01", "2001-01", "2001-02", "2001-03"],
            "qty": [3, 0, 1, 0, 1],
        }
    )
    stats = series_stats(demand).set_index("sku_id")
    assert stats.loc["A", "adi"] == pytest.approx(1.5)
    assert stats.loc["B", "n_periods"] == 2 and stats.loc["B", "adi"] == pytest.approx(2.0)
    assert sorted(demand_sizes(demand).tolist()) == [1, 1, 3]
