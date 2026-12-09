"""App-side planning: upload checks, classification, forecast, policies and traces."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from parts_planner import planner
from parts_planner.config import APP_DATA


def _long(series: dict[str, list[int]], start: str = "2020-01") -> pd.DataFrame:
    rows = []
    for sku, values in series.items():
        periods = pd.period_range(start, periods=len(values), freq="M").strftime("%Y-%m")
        pairs = zip(periods, values, strict=True)
        rows += [{"sku_id": sku, "period": p, "qty": v} for p, v in pairs]
    return pd.DataFrame(rows)


def test_check_demand_fills_missing_months_with_zero() -> None:
    raw = _long({"A": [1] * 14, "B": [2] * 14}).drop(index=[3, 20])
    out = planner.check_demand(raw)
    assert len(out) == 28 and out["qty"].dtype == "int64"
    assert out.set_index(["sku_id", "period"]).loc[("A", "2020-04"), "qty"] == 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda d: d.drop(columns="qty"), "faltan columnas"),
        (lambda d: d.assign(period="2020/01"), "YYYY-MM"),
        (lambda d: d.assign(qty=-1), "número entero"),
        (lambda d: d.assign(qty=1.5), "número entero"),
        (lambda d: pd.concat([d, d.head(1)]), "una sola vez"),
        (lambda d: d[d["period"] < "2020-06"], "meses"),
    ],
)
def test_check_demand_rejects_bad_uploads(change, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        planner.check_demand(change(_long({"A": [1] * 14})))


def test_check_demand_caps_the_number_of_skus() -> None:
    raw = _long({f"S{i}": [1] * 14 for i in range(5)})
    with pytest.raises(ValueError, match="hasta 4"):
        planner.check_demand(raw, max_skus=4)


def test_classify_demand_overrides_and_quadrants() -> None:
    demand = planner.check_demand(
        _long(
            {
                "inactive": [3, 0, 2] + [0] * 21,
                "single": [0] * 20 + [4, 0, 0, 0],
                "intermittent": [1, 0, 0] * 8,
                "lumpy": [1, 0, 0, 9, 0, 0, 2, 0, 0, 20, 0, 0] * 2,
                "smooth": [5] * 24,
            }
        )
    )
    cls = planner.classify_demand(demand).set_index("sku_id")
    assert cls.loc["inactive", "demand_class"] == "inactive"
    assert cls.loc["single", "demand_class"] == "insufficient"
    assert cls.loc["intermittent", "demand_class"] == "intermittent"
    assert cls.loc["lumpy", "demand_class"] == "lumpy"
    assert cls.loc["smooth", "demand_class"] == "smooth"
    assert cls.loc["smooth", "abc_class"] == "A" and cls.loc["inactive", "abc_class"] == "C"


def test_forecast_demand_methods_and_bands() -> None:
    demand = planner.check_demand(
        _long({"int": [1, 0, 0] * 8, "lumpy": [1, 0, 0, 9, 0, 0, 2, 0, 0, 20, 0, 0] * 2})
    )
    fc = planner.forecast_demand(demand, planner.classify_demand(demand))
    assert fc["period"].unique().tolist() == ["2022-01", "2022-02", "2022-03"]
    methods = fc.drop_duplicates("sku_id").set_index("sku_id")["method"]
    assert methods.to_dict() == {"int": "TSB", "lumpy": "WindowAverage"}
    q = fc[[planner.qcol(t) for t in planner.QUANTILES]].to_numpy()
    assert (np.diff(q, axis=1) >= 0).all()
    lumpy = fc[fc["sku_id"] == "lumpy"].iloc[0]
    assert lumpy["yhat"] == pytest.approx(32 / 12)  # mean of the last 12 months


@pytest.fixture(scope="module")
def upload(toy_demand) -> dict:
    demand = toy_demand[toy_demand["sku_id"].isin([f"T{i}" for i in range(1, 41)])]
    return planner.plan_upload(planner.check_demand(demand), planner.UploadParams(reps=8))


def test_plan_upload_bundle_shapes(upload) -> None:
    assert set(planner.BUNDLE_TABLES) <= set(upload)
    n_targets = 1 + len(planner.inv.InventoryConfig().frontier_targets)
    assert len(upload["frontier"]) == 2 * n_targets
    assert len(upload["policy_by_target"]) == 40 * 2 * n_targets
    crit = upload["policy_by_target"].query("target_label == 'by criticality'")
    assert (crit["target"] == 0.95).all()  # criticality B by default
    assert upload["meta"]["validation"] is None
    assert upload["skus"]["method"].notna().all()


def test_sku_trace_shares_demand_between_strategies(upload) -> None:
    sku = upload["skus"]["sku_id"].iloc[0]
    runs = [
        planner.sku_trace(upload, sku, s, planner.CRITERIA_LABEL, 12, seed=3)
        for s in ("optimised", "normal baseline")
    ]
    demand = [r.loc[r["kind"] == "demand", ["time", "qty"]].reset_index(drop=True) for r in runs]
    pd.testing.assert_frame_equal(demand[0], demand[1])
    again = planner.sku_trace(upload, sku, "optimised", planner.CRITERIA_LABEL, 12, seed=3)
    pd.testing.assert_frame_equal(again, runs[0])


def test_versioned_sample_bundle_loads() -> None:
    bundle = planner.load_bundle(APP_DATA)
    assert bundle["meta"]["source"] == "sample"
    assert set(bundle["frontier"]["source"]) == {"simulated", "real demand"}
    ids = set(bundle["skus"]["sku_id"])
    assert ids == set(bundle["demand"]["sku_id"]) == set(bundle["forecasts"]["sku_id"])
    assert set(bundle["policy_by_target"]["target_label"]) == {
        planner.CRITERIA_LABEL,
        *[f"{t:g}" for t in planner.inv.InventoryConfig().frontier_targets],
    }
