"""App-side planning: the bundle of tables the app shows, for the sample or an uploaded CSV.

Light dependencies only (numpy, pandas and pure-Python package modules), so the same code runs
in Streamlit Community Cloud and in the browser (stlite/Pyodide). The sample bundle is
precomputed by the pipeline (`app_data.py`); an uploaded CSV is processed in memory with the
same rules and a smaller simulation budget, and never stored.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner import inventory as inv
from parts_planner import numpy_methods as nm
from parts_planner.intermittency import (
    abc_classes,
    demand_matrix,
    sb_quadrant,
    stats_from_matrix,
)
from parts_planner.simulate import trace

BUNDLE_TABLES = ("demand", "skus", "forecasts", "policy_by_target", "frontier")
QUANTILES = (0.025, 0.10, 0.25, 0.75, 0.90, 0.975)
CRITERIA_LABEL = "by criticality"
INACTIVE_MONTHS = 12
MAX_UPLOAD_SKUS = 300
MIN_MONTHS, MAX_MONTHS = 13, 120
PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
POLICY_COLUMNS = [
    "target_label",
    "strategy",
    "sku_id",
    "policy",
    "level",
    "order_up_to",
    "target",
    "fill",
    "demand_yr",
    "lost_yr",
    "on_hand_avg",
    "inventory_value",
    "holding_cost",
    "stockout_cost",
    "total_cost",
]


def qcol(tau: float) -> str:
    """Quantile column name, e.g. 0.025 -> 'q2.5'."""
    return f"q{100 * tau:g}"


# ---------------------------------------------------------------- loading and checking data


def load_bundle(folder: Path) -> dict:
    """Read the precomputed sample bundle written by `app_data.write_bundle`."""
    bundle = {name: pd.read_parquet(folder / f"{name}.parquet") for name in BUNDLE_TABLES}
    bundle["meta"] = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
    return bundle


def check_demand(raw: pd.DataFrame, max_skus: int = MAX_UPLOAD_SKUS) -> pd.DataFrame:
    """Validate an uploaded long table (sku_id, period YYYY-MM, qty) and fill missing months.

    Months between the first and last period with no row for a SKU count as zero demand.
    Raises ValueError with a message for the user (in Spanish, as the app).
    """
    missing = {"sku_id", "period", "qty"} - set(raw.columns)
    if missing:
        raise ValueError(f"faltan columnas: {', '.join(sorted(missing))}")
    df = raw[["sku_id", "period", "qty"]].copy()
    df["sku_id"] = df["sku_id"].astype(str).str.strip()
    df["period"] = df["period"].astype(str).str.strip()
    bad = ~df["period"].str.match(PERIOD)
    if bad.any():
        first = df.loc[bad, "period"].iloc[0]
        raise ValueError(f"period debe tener formato YYYY-MM (primer valor inválido: {first!r})")
    qty = pd.to_numeric(df["qty"], errors="coerce")
    if qty.isna().any() or (qty < 0).any() or (qty % 1 != 0).any():
        raise ValueError("qty debe ser un número entero mayor o igual a 0 en todas las filas")
    df["qty"] = qty.astype("int64")
    if df.duplicated(["sku_id", "period"]).any():
        raise ValueError("cada par (sku_id, period) debe aparecer una sola vez")
    n_skus = df["sku_id"].nunique()
    if n_skus > max_skus:
        raise ValueError(f"{n_skus} piezas: la demo en línea acepta hasta {max_skus}")
    periods = pd.period_range(df["period"].min(), df["period"].max(), freq="M").strftime("%Y-%m")
    if not MIN_MONTHS <= len(periods) <= MAX_MONTHS:
        raise ValueError(f"{len(periods)} meses: se necesitan entre {MIN_MONTHS} y {MAX_MONTHS}")
    full = pd.MultiIndex.from_product(
        [sorted(df["sku_id"].unique()), periods.to_numpy()], names=["sku_id", "period"]
    )
    out = df.set_index(["sku_id", "period"]).reindex(full, fill_value=0).reset_index()
    return out.astype({"sku_id": str, "period": str, "qty": "int64"})


# ---------------------------------------------------------------- classification and forecast


def classify_demand(demand: pd.DataFrame) -> pd.DataFrame:
    """Syntetos-Boylan class per SKU on its full history, with the pipeline's overrides.

    inactive (no demand in the last 12 months) and insufficient (< 2 demands) override the
    quadrant; ABC uses units in the last 12 months (an uploaded CSV has no costs).
    """
    ids, _, y = demand_matrix(demand)
    stats = stats_from_matrix(y)
    last = np.nan_to_num(y[:, -INACTIVE_MONTHS:])
    inactive = last.sum(axis=1) == 0
    quadrant = np.where(stats["n_demands"] >= 2, sb_quadrant(stats["adi"], stats["cv2"]), "")
    demand_class = np.where(
        inactive, "inactive", np.where(stats["n_demands"] < 2, "insufficient", quadrant)
    )
    annual = last.sum(axis=1)
    return stats.assign(
        sku_id=ids.astype(str),
        annual_qty=annual,
        demand_class=demand_class,
        abc_class=abc_classes(annual),
    )[
        [
            "sku_id",
            "n_demands",
            "zero_share",
            "adi",
            "cv2",
            "mean_size",
            "annual_qty",
            "demand_class",
            "abc_class",
        ]
    ]


def forecast_demand(demand: pd.DataFrame, classes: pd.DataFrame, h: int = 3) -> pd.DataFrame:
    """Next h months per SKU for an uploaded CSV.

    Point forecast: TSB for intermittent and smooth SKUs, WindowAverage(12) otherwise (the
    pipeline's per-class choice, using the methods available without statsforecast). Band:
    empirical quantiles of the SKU's last 24 monthly values (the policy's demand model), not
    a conformal interval.
    """
    ids, periods, y = demand_matrix(demand)
    y = np.nan_to_num(y)
    padded = np.hstack([y, np.full((len(ids), 1), np.nan)])
    cls = classes.set_index("sku_id").loc[ids.astype(str), "demand_class"].to_numpy()
    use_tsb = np.isin(cls, ["intermittent", "smooth"])
    yhat = np.where(use_tsb, nm.tsb(padded)[:, -1], nm.window_average(padded)[:, -1])
    yhat = np.nan_to_num(yhat)
    band = np.quantile(y[:, -24:], QUANTILES, axis=1).T  # (n, len(QUANTILES))
    future = pd.period_range(pd.Period(periods[-1], "M") + 1, periods=h, freq="M").strftime("%Y-%m")
    rows = pd.DataFrame(
        {
            "sku_id": np.repeat(ids.astype(str), h),
            "period": np.tile(future.to_numpy(), len(ids)),
            "h": np.tile(np.arange(1, h + 1), len(ids)),
            "method": np.repeat(np.where(use_tsb, "TSB", "WindowAverage"), h),
            "yhat": np.repeat(yhat, h),
        }
    )
    for j, tau in enumerate(QUANTILES):
        rows[qcol(tau)] = np.repeat(band[:, j], h)
    return rows


# ---------------------------------------------------------------- policy tables


def policy_by_target(
    costed: pd.DataFrame, master: pd.DataFrame, cfg: inv.InventoryConfig
) -> pd.DataFrame:
    """Chosen and baseline policy per SKU for the criticality targets and each frontier target."""
    grid = costed[costed["kind"].str.startswith("grid")]
    ids = master["sku_id"].astype(str).to_numpy()
    moq = master.set_index("sku_id")["moq"]
    crit_target = pd.Series(master["criticality"].map(cfg.targets).to_numpy(), index=ids)
    labels = [(CRITERIA_LABEL, crit_target, "baseline")]
    labels += [(f"{t:g}", pd.Series(t, index=ids), f"baseline@{t:g}") for t in cfg.frontier_targets]
    parts = []
    for label, target, base_kind in labels:
        opt = inv.choose(grid, target).assign(strategy="optimised")
        base = costed[costed["kind"] == base_kind].assign(strategy="normal baseline")
        for part in (opt, base):
            part = part.assign(target_label=label, target=part["sku_id"].map(target))
            parts.append(part)
    out = pd.concat(parts, ignore_index=True)
    out["order_up_to"] = np.where(
        out["policy"] == "RS", out["level"], out["level"] + out["sku_id"].map(moq).to_numpy()
    )
    return out[POLICY_COLUMNS]


def frontier_table(pbt: pd.DataFrame, source: str = "simulated") -> pd.DataFrame:
    """Portfolio totals per (target, strategy) from a policy_by_target table."""
    rows = []
    for (label, strategy), part in pbt.groupby(["target_label", "strategy"], sort=False):
        t = inv.totals(part)
        rows.append({"source": source, "target_label": label, "strategy": strategy, **t.to_dict()})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- uploaded data


@dataclass(frozen=True)
class UploadParams:
    """Assumptions for an uploaded CSV, which carries no costs or lead times."""

    unit_cost: float = 40.0
    criticality: str = "B"
    lead_time_mean_d: float = 21.0
    lead_time_cv: float = 0.3
    moq: int = 1
    reps: int = 20
    seed: int = 42


def plan_upload(demand: pd.DataFrame, params: UploadParams | None = None) -> dict:
    """Classification, forecast and policies for a checked upload (same bundle as the sample)."""
    params = params or UploadParams()
    ids = sorted(demand["sku_id"].unique())
    master = pd.DataFrame(
        {
            "sku_id": ids,
            "unit_cost": params.unit_cost,
            "criticality": params.criticality,
            "lead_time_mean_d": params.lead_time_mean_d,
            "lead_time_cv": params.lead_time_cv,
            "moq": params.moq,
        }
    )
    cfg = replace(inv.InventoryConfig(), reps=params.reps, chunk_skus=100)
    as_of = demand["period"].max()
    study = inv.run_study(demand, master, as_of, cfg, params.seed, cfg.frontier_targets)
    pbt = policy_by_target(study["costed"], study["master"], cfg)
    classes = classify_demand(demand)
    skus = classes.merge(master, on="sku_id")
    forecasts = forecast_demand(demand, classes)
    skus["method"] = skus["sku_id"].map(
        forecasts.drop_duplicates("sku_id").set_index("sku_id")["method"]
    )
    meta = {
        "source": "upload",
        "as_of": as_of,
        "history_months": cfg.history_months,
        "reps": cfg.reps,
        "months": cfg.months,
        "holding_rate": cfg.holding_rate,
        "penalty_mult": cfg.penalty_mult,
        "targets": cfg.targets,
        "demand_model": cfg.demand_model,
        "validation": None,
        "band": "cuantiles empíricos de los últimos 24 meses",
    }
    return {
        "demand": demand,
        "skus": skus,
        "forecasts": forecasts,
        "policy_by_target": pbt,
        "frontier": frontier_table(pbt),
        "meta": meta,
    }


def sku_trace(
    bundle: dict, sku: str, strategy: str, target_label: str, months: int, seed: int
) -> pd.DataFrame:
    """One simulated run of a SKU's policy (bootstrap of its last 24 months, as in the study)."""
    meta = bundle["meta"]
    row = bundle["skus"].set_index("sku_id").loc[sku]
    pbt = bundle["policy_by_target"]
    pol = pbt[
        (pbt["sku_id"] == sku)
        & (pbt["strategy"] == strategy)
        & (pbt["target_label"] == target_label)
    ].iloc[0]
    _, hist = inv.history(
        bundle["demand"][bundle["demand"]["sku_id"] == sku], meta["as_of"], meta["history_months"]
    )
    rng = np.random.default_rng(seed)
    demand, day, lead = inv.draws(
        hist, np.array([row["lead_time_mean_d"]]), np.array([row["lead_time_cv"]]), 1, months, rng
    )
    events = trace(pol["policy"], pol["level"], row["moq"], demand[0, 0], day[0, 0], lead[0, 0])
    return pd.DataFrame(events).assign(strategy=strategy)
