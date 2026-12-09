"""The app bundle export: built from the processed tables, small, and readable by the app."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from parts_planner import app_data, classify, inventory, planner, synth


@pytest.fixture(scope="module")
def processed(tmp_path_factory, toy_demand):
    """Processed folder for 40 toy SKUs: demand, master, classes, forecasts, policies."""
    out = tmp_path_factory.mktemp("processed")
    demand = toy_demand[toy_demand["sku_id"].isin([f"T{i}" for i in range(1, 41)])]
    master = synth.make_sku_master(demand, np.random.default_rng(0))
    demand.to_parquet(out / "demand.parquet", index=False)
    master.to_parquet(out / "sku_master.parquet", index=False)
    classes = classify.classify(demand, master).assign(dataset="carparts")
    classes.to_parquet(out / "classification.parquet", index=False)
    periods = ["2002-04", "2002-05", "2002-06"]
    fc = pd.DataFrame(
        {
            "sku_id": np.repeat(sorted(demand["sku_id"].unique()), 3),
            "cutoff": "2002-03",
            "period": periods * 40,
            "h": [1, 2, 3] * 40,
            "method": "TSB",
            "demand_class": "intermittent",
            "group": "intermittent",
            "yhat": 1.0,
        }
    )
    for tau in planner.QUANTILES:
        fc[planner.qcol(tau)] = tau * 4
    fc.to_parquet(out / "forecasts.parquet", index=False)
    cfg = replace(
        inventory.InventoryConfig(),
        reps=3,
        months=6,
        warmup=1,
        grid_size=4,
        frontier_targets=(0.9, 0.95),
        chunk_skus=20,
    )
    inventory.run(processed_dir=out, reports_dir=out / "reports", cfg=cfg, seed=1)
    return out, cfg


def test_bundle_roundtrip_and_contents(processed, tmp_path) -> None:
    folder, cfg = processed
    bundle = app_data.build_bundle(folder, cfg)
    app_data.write_bundle(bundle, tmp_path)
    loaded = planner.load_bundle(tmp_path)
    for name in planner.BUNDLE_TABLES:
        pd.testing.assert_frame_equal(loaded[name], bundle[name])
    assert loaded["meta"]["validation"] == {
        "as_of": cfg.validation_as_of,
        "first": "2001-01",
        "last": "2002-03",
    }
    front = loaded["frontier"]
    assert set(front["source"]) == {"simulated", "real demand"}
    assert len(front) == 2 * 2 * (1 + len(cfg.frontier_targets))
    assert len(loaded["skus"]) == 40 and loaded["skus"]["method"].eq("TSB").all()
    assert len(loaded["policy_by_target"]) == 40 * 2 * (1 + len(cfg.frontier_targets))


def test_write_bundle_refuses_a_large_folder(processed, tmp_path, monkeypatch) -> None:
    folder, cfg = processed
    monkeypatch.setattr(app_data, "MAX_VERSIONED_MB", 0.001)
    with pytest.raises(ValueError, match="MB"):
        app_data.write_bundle(app_data.build_bundle(folder, cfg), tmp_path)
