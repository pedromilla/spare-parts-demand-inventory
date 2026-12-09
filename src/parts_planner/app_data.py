"""Write the app's precomputed sample bundle to data/app/ (Car Parts SKUs, small files).

Run at the end of `make evaluate`. Reads the processed tables, reshapes them into the bundle
the app reads (`planner.load_bundle`) and checks that the folder stays below the versioning
limit.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pandas as pd

from parts_planner import inventory as inv
from parts_planner import planner
from parts_planner.config import APP_DATA, MAX_VERSIONED_MB, PROCESSED

log = logging.getLogger(__name__)

SKU_COLUMNS = [
    "sku_id",
    "n_demands",
    "zero_share",
    "adi",
    "cv2",
    "mean_size",
    "annual_qty",
    "annual_value",
    "demand_class",
    "abc_class",
    "unit_cost",
    "criticality",
    "lead_time_mean_d",
    "lead_time_cv",
    "moq",
    "method",
]


def build_bundle(processed_dir: Path = PROCESSED, cfg: inv.InventoryConfig | None = None) -> dict:
    """Assemble the sample bundle from the processed tables."""
    cfg = cfg or inv.InventoryConfig()
    demand = pd.read_parquet(processed_dir / "demand.parquet")
    ids = sorted(demand["sku_id"].unique())
    classes = pd.read_parquet(processed_dir / "classification.parquet")
    classes = classes[classes["dataset"] == "carparts"]
    master = pd.read_parquet(processed_dir / "sku_master.parquet")
    master = master[master["sku_id"].isin(ids)].sort_values("sku_id").reset_index(drop=True)
    forecasts = pd.read_parquet(processed_dir / "forecasts.parquet")
    method = forecasts.drop_duplicates("sku_id").set_index("sku_id")["method"]
    skus = classes.merge(master, on="sku_id").assign(method=lambda d: d["sku_id"].map(method))
    costed = pd.read_parquet(processed_dir / inv.GRID_FILE)
    pbt = planner.policy_by_target(costed, master, cfg)
    oos = pd.read_parquet(processed_dir / inv.OOS_FILE)
    real = pd.DataFrame(
        {
            "source": "real demand",
            "target_label": oos["target"],
            "strategy": oos["strategy"],
            "total_cost": oos["real total_cost"],
            "holding_cost": oos["real total_cost"] - oos["real stockout_cost"],
            "stockout_cost": oos["real stockout_cost"],
            "inventory_value": oos["real inventory_value"],
            "fill": oos["real fill"],
            "target_met": oos["real target_met"],
        }
    )
    later = sorted(demand.loc[demand["period"] > cfg.validation_as_of, "period"].unique())
    meta = {
        "source": "sample",
        "as_of": demand["period"].max(),
        "history_months": cfg.history_months,
        "reps": cfg.reps,
        "months": cfg.months,
        "holding_rate": cfg.holding_rate,
        "penalty_mult": cfg.penalty_mult,
        "targets": cfg.targets,
        "demand_model": str(oos["demand_model"].iloc[0]),
        "validation": {"as_of": cfg.validation_as_of, "first": later[0], "last": later[-1]},
        "band": "split-conformal interval of the selected method (backtest residuals)",
    }
    return {
        "demand": demand,
        "skus": skus[SKU_COLUMNS],
        "forecasts": forecasts.drop(columns=["cutoff", "demand_class", "group"]),
        "policy_by_target": pbt,
        "frontier": pd.concat([planner.frontier_table(pbt), real], ignore_index=True),
        "meta": meta,
    }


def write_bundle(bundle: dict, folder: Path = APP_DATA) -> Path:
    """Write the bundle as parquet files plus meta.json and check the folder size."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in planner.BUNDLE_TABLES:
        bundle[name].to_parquet(folder / f"{name}.parquet", index=False)
    (folder / "meta.json").write_text(
        json.dumps(bundle["meta"], indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    size_mb = sum(f.stat().st_size for f in folder.iterdir() if f.is_file()) / 1e6
    if size_mb >= MAX_VERSIONED_MB:
        raise ValueError(f"data/app is {size_mb:.1f} MB, above {MAX_VERSIONED_MB} MB")
    log.info("wrote app bundle to %s (%.2f MB)", folder, size_mb)
    return folder


def run(processed_dir: Path = PROCESSED, folder: Path = APP_DATA) -> Path:
    """Build and write the sample bundle."""
    return write_bundle(build_bundle(processed_dir), folder)
