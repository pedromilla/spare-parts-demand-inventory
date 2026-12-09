"""SKU classification: Syntetos-Boylan demand pattern x ABC by annual consumption value.

Only months up to `as_of` are used, so the same function serves rolling-origin backtests
without look-ahead. ADI follows the Croston convention (months after the last demand are
not an interval yet); the `inactive` flag catches those trailing gaps instead, and it takes
precedence over the demand pattern because such SKUs need an obsolescence review.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED, REPORTS
from parts_planner.intermittency import demand_matrix, stats_from_matrix
from parts_planner.markdown import md_table
from parts_planner.schemas import CLASSIFICATION_SCHEMA, DEMAND_SCHEMA, SKU_MASTER_SCHEMA

log = logging.getLogger(__name__)

CLASSIFICATION_FILE = "classification.parquet"
SB_CLASSES = ("smooth", "erratic", "intermittent", "lumpy")


@dataclass(frozen=True)
class ClassifyConfig:
    """Cut-offs. ADI and CV² cut-offs are Syntetos-Boylan's; the rest are conventions."""

    adi_cut: float = 1.32
    cv2_cut: float = 0.49
    inactive_months: int = 12
    value_months: int = 12
    abc_cuts: tuple[float, float] = (0.80, 0.95)  # cumulative value share for A and B


def sb_quadrant(adi: np.ndarray, cv2: np.ndarray, cfg: ClassifyConfig | None = None) -> np.ndarray:
    """Syntetos-Boylan quadrant; values on a cut-off go to the more irregular side."""
    cfg = cfg or ClassifyConfig()
    adi, cv2 = np.asarray(adi, dtype=float), np.asarray(cv2, dtype=float)
    frequent, stable = adi < cfg.adi_cut, cv2 < cfg.cv2_cut
    return np.select(
        [frequent & stable, frequent, stable], ["smooth", "erratic", "intermittent"], "lumpy"
    )


def abc_classes(value: np.ndarray, cuts: tuple[float, float] = (0.80, 0.95)) -> np.ndarray:
    """A/B/C by share of total value: a SKU is A while the value ranked above it is < 80 %."""
    value = np.nan_to_num(np.asarray(value, dtype=float))
    out = np.full(len(value), "C", dtype=object)
    total = value.sum()
    if total <= 0:
        return out.astype(str)
    order = np.argsort(-value, kind="stable")
    share = value[order] / total
    before = np.cumsum(share) - share
    ranked = np.where(before < cuts[0], "A", np.where(before < cuts[1], "B", "C"))
    ranked[value[order] <= 0] = "C"
    out[order] = ranked
    return out.astype(str)


def classify(
    demand: pd.DataFrame,
    master: pd.DataFrame,
    as_of: str | None = None,
    cfg: ClassifyConfig | None = None,
) -> pd.DataFrame:
    """Classify every SKU of a demand table using months up to `as_of` (YYYY-MM) only."""
    cfg = cfg or ClassifyConfig()
    past = demand if as_of is None else demand[demand["period"] <= as_of]
    if past.empty:
        raise ValueError(f"no demand on or before {as_of}")
    ids, periods, y = demand_matrix(past)
    costs = master.set_index("sku_id")["unit_cost"].reindex(ids)
    if costs.isna().any():
        raise ValueError(f"{int(costs.isna().sum())} SKUs have no unit_cost in the master")
    stats = stats_from_matrix(y)
    recent = y[:, -cfg.inactive_months :]
    inactive = ~(np.nan_to_num(recent) > 0).any(axis=1)
    window = y[:, -cfg.value_months :]
    observed = (~np.isnan(window)).sum(axis=1)
    mean_qty = np.nansum(window, axis=1) / np.maximum(observed, 1)
    annual_qty = 12 * mean_qty
    annual_value = annual_qty * costs.to_numpy()
    sb = np.where(
        stats["n_demands"] >= 2, sb_quadrant(stats["adi"], stats["cv2"], cfg), "insufficient"
    )
    demand_class = np.where(inactive, "inactive", sb)
    abc = abc_classes(annual_value, cfg.abc_cuts)
    out = stats.assign(
        sku_id=ids.astype(str),
        annual_qty=annual_qty,
        annual_value=annual_value,
        sb_class=sb.astype(str),
        inactive=inactive,
        demand_class=demand_class.astype(str),
        abc_class=abc,
        segment=[f"{a}-{d}" for a, d in zip(abc, demand_class, strict=True)],
        as_of=str(periods[-1]),
    )
    cols = ["sku_id", *stats.columns, "annual_qty", "annual_value", "sb_class", "inactive"]
    out = out[[*cols, "demand_class", "abc_class", "segment", "as_of"]]
    return CLASSIFICATION_SCHEMA.validate(out)


def crosstab(classes: pd.DataFrame) -> pd.DataFrame:
    """SKU count and share of annual value per demand class (rows) and ABC class (columns)."""
    order = [*SB_CLASSES, "insufficient", "inactive"]
    counts = pd.crosstab(classes["demand_class"], classes["abc_class"]).reindex(
        index=order, columns=["A", "B", "C"], fill_value=0
    )
    value = classes.groupby("demand_class")["annual_value"].sum().reindex(order, fill_value=0)
    total = value.sum()
    return counts.assign(
        total=counts.sum(axis=1),
        value_share=value / total if total > 0 else 0.0,
    )


def _formatted(table: pd.DataFrame) -> pd.DataFrame:
    """Crosstab with the value share as a percentage, for the report."""
    share = table["value_share"].map(lambda v: f"{v:.1%}")
    return table.drop(columns="value_share").assign(**{"value share": share})


def summary_report(results: dict[str, pd.DataFrame], cfg: ClassifyConfig) -> str:
    """Markdown summary of the classification of each dataset."""
    out = [
        "# SKU classification",
        "",
        "Generated by `make features` (`src/parts_planner/classify.py`). Do not edit by hand.",
        "",
        f"- Demand pattern: Syntetos-Boylan with ADI cut-off {cfg.adi_cut} and CV² cut-off "
        f"{cfg.cv2_cut} (values on a cut-off go to the more irregular class). "
        "`insufficient`: fewer than 2 demands, CV² undefined.",
        f"- `inactive`: no demand in the last {cfg.inactive_months} months; it overrides the "
        "demand pattern (review for obsolescence).",
        f"- ABC by annual consumption value (mean monthly units over the last "
        f"{cfg.value_months} months x 12 x unit cost): A up to {cfg.abc_cuts[0]:.0%} of "
        f"value, B up to {cfg.abc_cuts[1]:.0%}, C the rest.",
        "- Unit costs come from the synthetic SKU master, so ABC classes are "
        "assumption-dependent: the last column of each section compares them with ABC by "
        "units (cost ignored).",
    ]
    for name, classes in results.items():
        by_volume = abc_classes(classes["annual_qty"].to_numpy(), cfg.abc_cuts)
        changed = float((by_volume != classes["abc_class"].to_numpy()).mean())
        out += [
            "",
            f"## {name} (as of {classes['as_of'].iat[0]}, {len(classes)} SKUs)",
            "",
            md_table(_formatted(crosstab(classes)), "demand class"),
            "",
            f"ABC by value vs ABC by units: {changed:.1%} of SKUs change class.",
        ]
    return "\n".join([*out, ""])


def run(processed_dir: Path = PROCESSED, reports_dir: Path = REPORTS) -> Path:
    """Classify the real and synthetic demand with the SKU master; write table and report."""
    cfg = ClassifyConfig()
    master = SKU_MASTER_SCHEMA.validate(pd.read_parquet(processed_dir / "sku_master.parquet"))
    sources = {"carparts": "demand.parquet", "synthetic": "synthetic_demand.parquet"}
    results = {}
    for name, file in sources.items():
        demand = DEMAND_SCHEMA.validate(pd.read_parquet(processed_dir / file))
        results[name] = classify(demand, master, cfg=cfg)
    table = pd.concat([df.assign(dataset=name) for name, df in results.items()], ignore_index=True)
    table.to_parquet(processed_dir / CLASSIFICATION_FILE, index=False)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out = reports_dir / "classification.md"
    out.write_text(summary_report(results, cfg), encoding="utf-8", newline="\n")
    counts = results["carparts"]["demand_class"].value_counts().to_dict()
    log.info("wrote %s (%s rows); carparts %s", CLASSIFICATION_FILE, len(table), counts)
    return out
