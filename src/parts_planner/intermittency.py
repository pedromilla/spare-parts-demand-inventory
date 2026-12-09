"""Per-SKU intermittency statistics (ADI, CV², zero share, size) on the long demand table."""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd


def demand_matrix(demand: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Pivot a long demand table to (sku_ids, periods, Y); Y is NaN where a SKU has no row."""
    wide = demand.pivot(index="sku_id", columns="period", values="qty").sort_index(axis=1)
    return wide.index.to_numpy(), wide.columns.to_numpy(), wide.to_numpy(dtype=float)


def stats_from_matrix(y: np.ndarray) -> pd.DataFrame:
    """Statistics per row of Y, counting only observed (non-NaN) months.

    ADI follows Croston's interval convention: the mean interval between demands, with the
    first interval counted from the first observed month, i.e. position of the last demand
    divided by the number of demands. CV² is the squared coefficient of variation of the
    non-zero sizes (sample variance; NaN with fewer than two demands).
    """
    observed = ~np.isnan(y)
    position = np.cumsum(observed, axis=1)
    nonzero = observed & (np.nan_to_num(y) > 0)
    n_periods = observed.sum(axis=1)
    n_demands = nonzero.sum(axis=1)
    last_pos = np.where(nonzero, position, 0).max(axis=1)
    sizes = np.where(nonzero, y, np.nan)
    with warnings.catch_warnings(), np.errstate(invalid="ignore", divide="ignore"):
        warnings.simplefilter("ignore", RuntimeWarning)
        mean_size = np.nanmean(sizes, axis=1)
        var_size = np.nanvar(sizes, axis=1, ddof=1)
        adi = np.where(n_demands > 0, last_pos / n_demands, np.nan)
        cv2 = np.where(n_demands > 1, var_size / mean_size**2, np.nan)
    return pd.DataFrame(
        {
            "n_periods": n_periods,
            "n_demands": n_demands,
            "zero_share": 1 - n_demands / np.maximum(n_periods, 1),
            "adi": adi,
            "cv2": cv2,
            "mean_size": mean_size,
        }
    )


def series_stats(demand: pd.DataFrame) -> pd.DataFrame:
    """Intermittency statistics per SKU of a long demand table (sku_id, period, qty)."""
    ids, _, y = demand_matrix(demand)
    stats = stats_from_matrix(y)
    stats.insert(0, "sku_id", ids)
    return stats


def demand_sizes(demand: pd.DataFrame) -> np.ndarray:
    """All non-zero monthly quantities, pooled across SKUs."""
    qty = demand["qty"].to_numpy()
    return qty[qty > 0]


ADI_CUT = 1.32  # Syntetos-Boylan cut-offs
CV2_CUT = 0.49


def sb_quadrant(
    adi: np.ndarray, cv2: np.ndarray, adi_cut: float = ADI_CUT, cv2_cut: float = CV2_CUT
) -> np.ndarray:
    """Syntetos-Boylan quadrant; values on a cut-off go to the more irregular side."""
    adi, cv2 = np.asarray(adi, dtype=float), np.asarray(cv2, dtype=float)
    frequent, stable = adi < adi_cut, cv2 < cv2_cut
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
