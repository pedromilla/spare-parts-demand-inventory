"""Tests for the statsforecast backtest and the train/evaluate stages (small data)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from parts_planner import evaluation, forecast, synth
from tests.conftest import make_toy_demand

pytest.importorskip("statsforecast")


@pytest.fixture(scope="module")
def small() -> pd.DataFrame:
    return make_toy_demand(n_skus=6, n_months=30, seed=4)


def test_backtest_shape_horizons_and_no_look_ahead(small) -> None:
    """Rows per SKU x cutoff x horizon x method; fits only see months up to the cutoff."""
    bt = forecast.backtest(small, h=3, n_windows=3)
    assert len(bt) == 6 * 3 * 3 * len(forecast.METHODS)
    assert set(bt["h"]) == {1, 2, 3}
    assert sorted(bt["cutoff"].unique()) == ["2000-01", "2000-02", "2000-03"]
    assert (bt["yhat"] >= 0).all()
    wa = bt[(bt["method"] == forecast.BASELINE) & (bt["h"] == 1)]
    for _, row in wa.iterrows():
        past = small[(small["sku_id"] == row["sku_id"]) & (small["period"] <= row["cutoff"])]
        assert row["yhat"] == pytest.approx(past["qty"].tail(12).mean())
        actual = small[(small["sku_id"] == row["sku_id"]) & (small["period"] == row["period"])]
        assert row["y"] == actual["qty"].iat[0]


def test_forecast_future_starts_after_last_month(small) -> None:
    future = forecast.forecast_future(small, h=3)
    assert len(future) == 6 * 3 * len(forecast.METHODS)
    assert sorted(future["period"].unique()) == ["2000-07", "2000-08", "2000-09"]
    assert future["y"].isna().all() and (future["cutoff"] == "2000-06").all()


def test_train_and_evaluate_end_to_end(tmp_path) -> None:
    """make train + make evaluate on 30 SKUs: forecasts, quantiles and report."""
    demand = make_toy_demand(n_skus=30, n_months=51, seed=5)
    demand.to_parquet(tmp_path / "demand.parquet", index=False)
    synth.make_sku_master(demand, np.random.default_rng(0)).to_parquet(
        tmp_path / "sku_master.parquet", index=False
    )
    forecast.run(processed_dir=tmp_path, n_jobs=1)
    out = evaluation.run(processed_dir=tmp_path, reports_dir=tmp_path / "reports")
    final = pd.read_parquet(tmp_path / evaluation.FORECASTS_FILE)
    assert len(final) == 30 * forecast.H
    qcols = [evaluation.qcol(t) for t in evaluation.QUANTILES]
    q = final[qcols].to_numpy()
    assert not np.isnan(q).any() and (np.diff(q, axis=1) >= -1e-9).all() and (q >= 0).all()
    text = out.read_text(encoding="utf-8")
    assert "## Result on the evaluation windows" in text and "Paired difference" in text
