"""Backtest evaluation (`make evaluate`): intervals, metrics and method selection per class.

Window roles over the rolling-origin cutoffs (oldest first):
1. calibration: only feed the residual pool used for intervals;
2. selection: choose a method per demand-class group (lowest scaled pinball, fixed before
   the first run; ties broken by MASE);
3. evaluation: compare the selection with the baseline on windows not used to choose.

Intervals are split-conformal on scaled signed residuals pooled across SKUs of the same
group, method and horizon, using only forecasts whose month is on or before the cutoff.
"""

from __future__ import annotations

import logging
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.classify import classify
from parts_planner.config import PROCESSED, REPORTS, SEED
from parts_planner.forecast import BACKTEST_FILE, BASELINE, FUTURE_FILE, METHODS
from parts_planner.intermittency import demand_matrix
from parts_planner.markdown import md_table
from parts_planner.schemas import DEMAND_SCHEMA, SKU_MASTER_SCHEMA

log = logging.getLogger(__name__)

LEVELS = (50, 80, 95)
QUANTILES = tuple(sorted({q for lv in LEVELS for q in ((1 - lv / 100) / 2, (1 + lv / 100) / 2)}))
N_CALIBRATION = 6
N_SELECTION = 6
N_BOOTSTRAP = 1000
MIN_CALIBRATION = 30  # residuals per (method, horizon, group) needed for an interval
# Groups for selection: classes with very few SKUs join the closest class by CV² side.
GROUP_OF = {
    "smooth": "intermittent",
    "intermittent": "intermittent",
    "erratic": "lumpy",
    "lumpy": "lumpy",
    "insufficient": "inactive",
    "inactive": "inactive",
}
GROUPS = ("intermittent", "lumpy", "inactive")
FORECASTS_FILE = "forecasts.parquet"
SCORED_FILE = "backtest_scored.parquet"


def qcol(tau: float) -> str:
    """Column name of a quantile forecast."""
    return f"q{tau * 100:g}"


def scales(demand: pd.DataFrame, cutoffs: list[str]) -> pd.DataFrame:
    """MASE scale per SKU and cutoff: mean absolute monthly change up to the cutoff."""
    ids, periods, y = demand_matrix(demand)
    frames = []
    for cutoff in cutoffs:
        k = int(np.searchsorted(periods, cutoff, side="right"))
        with warnings.catch_warnings(), np.errstate(invalid="ignore"):
            warnings.simplefilter("ignore", RuntimeWarning)
            scale = np.nanmean(np.abs(np.diff(y[:, :k], axis=1)), axis=1)
        frames.append(pd.DataFrame({"sku_id": ids.astype(str), "cutoff": cutoff, "scale": scale}))
    return pd.concat(frames, ignore_index=True)


def groups(demand: pd.DataFrame, master: pd.DataFrame, cutoffs: list[str]) -> pd.DataFrame:
    """Demand class and selection group of every SKU, classified as of each cutoff."""
    frames = [
        classify(demand, master, as_of=c)[["sku_id", "demand_class"]].assign(cutoff=c)
        for c in cutoffs
    ]
    out = pd.concat(frames, ignore_index=True)
    return out.assign(group=out["demand_class"].map(GROUP_OF))


def prepare(forecasts: pd.DataFrame, demand: pd.DataFrame, master: pd.DataFrame) -> pd.DataFrame:
    """Attach scale, class and group (as of each cutoff) to forecast rows.

    `scale_eff` replaces a zero or undefined scale by the median positive scale of the
    group at that cutoff (else of all SKUs at that cutoff, else 1), so intervals exist for
    every row; metrics still need scale > 0.
    """
    cutoffs = sorted(forecasts["cutoff"].unique())
    keys = scales(demand, cutoffs).merge(groups(demand, master, cutoffs), on=["sku_id", "cutoff"])
    positive = keys["scale"].where(keys["scale"] > 0)
    by_group = positive.groupby([keys["cutoff"], keys["group"]]).transform("median")
    by_cutoff = positive.groupby(keys["cutoff"]).transform("median")
    keys["scale_eff"] = positive.fillna(by_group).fillna(by_cutoff).fillna(1.0)
    return forecasts.merge(keys, on=["sku_id", "cutoff"], how="left", validate="many_to_one")


def _pool_quantiles(pool: pd.DataFrame, keys: list[str], min_size: int) -> pd.DataFrame:
    """Quantiles of scaled residuals per key, for pools with at least min_size residuals."""
    grouped = pool.groupby(keys)["r"]
    q = grouped.quantile(list(QUANTILES)).unstack()
    return q[grouped.size().reindex(q.index) >= min_size]


def add_intervals(df: pd.DataFrame, min_calibration: int = MIN_CALIBRATION) -> pd.DataFrame:
    """Quantile forecasts from residuals known at each cutoff (no look-ahead).

    For cutoff c the calibration pool is every earlier forecast of the same method, horizon
    and group whose month is <= c; a group with fewer than `min_calibration` residuals uses
    the pool of all groups. Quantiles are clipped at 0.
    """
    df = df.copy()
    known = df["y"].notna()
    df["r"] = np.where(known, (df["y"] - df["yhat"]) / df["scale_eff"], np.nan)
    keys = ["method", "h", "group"]
    for tau in QUANTILES:
        df[qcol(tau)] = np.nan
    for cutoff in sorted(df["cutoff"].unique()):
        pool = df[known & (df["period"] <= cutoff)]
        if pool.empty:
            continue
        q_group = _pool_quantiles(pool, keys, min_calibration)
        q_all = _pool_quantiles(pool, keys[:2], min_calibration)
        target = df.index[df["cutoff"] == cutoff]
        rq = df.loc[target, keys].merge(q_group, left_on=keys, right_index=True, how="left")
        fallback = df.loc[target, keys[:2]].merge(
            q_all, left_on=keys[:2], right_index=True, how="left"
        )
        rq = rq.fillna(fallback)
        for tau in QUANTILES:
            value = df.loc[target, "yhat"] + df.loc[target, "scale_eff"] * rq[tau].to_numpy()
            df.loc[target, qcol(tau)] = np.maximum(value, 0.0)
    return df.drop(columns="r")


def pinball(y: np.ndarray, q: np.ndarray, tau: float) -> np.ndarray:
    """Pinball (quantile) loss."""
    diff = np.asarray(y, dtype=float) - np.asarray(q, dtype=float)
    return np.maximum(tau * diff, (tau - 1) * diff)


def score(df: pd.DataFrame) -> pd.DataFrame:
    """Scaled errors per row; NaN where the scale is 0 or intervals are missing."""
    ok = (df["scale"] > 0) & df["y"].notna() & df[qcol(QUANTILES[0])].notna()
    s = df["scale"].where(ok)
    loss = sum(pinball(df["y"], df[qcol(t)], t) for t in QUANTILES) / len(QUANTILES)
    out = df.assign(
        ae_s=(df["y"] - df["yhat"]).abs() / s,
        err_s=(df["yhat"] - df["y"]) / s,
        pinball_s=loss / s,
    )
    for lv in LEVELS:
        lo, hi = qcol((1 - lv / 100) / 2), qcol((1 + lv / 100) / 2)
        cover = ((df["y"] >= df[lo]) & (df["y"] <= df[hi])).astype(float)
        out[f"cov{lv}"] = cover.where(ok)
    return out


def summarize(scored: pd.DataFrame, by: list[str] | None = None) -> pd.DataFrame:
    """Mean MASE, scaled bias, scaled pinball and coverage (rows with valid metrics)."""
    valid = scored[scored["ae_s"].notna()]
    agg = {"mase": ("ae_s", "mean"), "bias": ("err_s", "mean"), "pinball": ("pinball_s", "mean")}
    agg |= {f"cov{lv}": (f"cov{lv}", "mean") for lv in LEVELS}
    agg["rows"] = ("ae_s", "size")
    if not by:
        return valid.assign(_all="all").groupby("_all").agg(**agg)
    return valid.groupby(by).agg(**agg)


def window_roles(
    cutoffs: list[str], n_calibration: int = N_CALIBRATION, n_selection: int = N_SELECTION
) -> dict[str, str]:
    """Role of each backtest cutoff (oldest first)."""
    ordered = sorted(cutoffs)
    if len(ordered) <= n_calibration + n_selection:
        raise ValueError("need more cutoffs than calibration + selection windows")
    roles = ["calibration"] * n_calibration + ["selection"] * n_selection
    roles += ["evaluation"] * (len(ordered) - len(roles))
    return dict(zip(ordered, roles, strict=True))


def select(scored: pd.DataFrame) -> pd.Series:
    """Method per group with the lowest mean scaled pinball (ties: lowest MASE).

    Groups without scored rows fall back to the baseline.
    """
    table = summarize(scored, ["group", "method"]).reset_index()
    table = table.sort_values(["group", "pinball", "mase", "method"])
    chosen = table.groupby("group")["method"].first()
    return chosen.reindex(list(GROUPS)).fillna(BASELINE).rename("method")


def best_single(scored: pd.DataFrame) -> str:
    """Single method with the lowest mean scaled pinball over all groups."""
    table = summarize(scored, ["method"]).sort_values(["pinball", "mase"])
    return str(table.index[0])


def apply_selection(scored: pd.DataFrame, selection: pd.Series) -> pd.DataFrame:
    """Rows of the method selected for each row's group."""
    chosen = scored["group"].map(selection)
    return scored[scored["method"] == chosen]


def strategies(scored: pd.DataFrame, selection: pd.Series, single: str) -> pd.DataFrame:
    """Evaluation table: per-class selection, best single method, baseline and every method."""
    rows = {
        "per-class selection": summarize(apply_selection(scored, selection)),
        f"best single ({single})": summarize(scored[scored["method"] == single]),
        f"baseline ({BASELINE}(12))": summarize(scored[scored["method"] == BASELINE]),
    }
    rows |= {m: summarize(scored[scored["method"] == m]) for m in METHODS}
    table = pd.concat(rows).droplevel(1)
    table.index.name = "strategy"
    return table


def paired_bootstrap(
    scored: pd.DataFrame,
    selection: pd.Series,
    metric: str = "pinball_s",
    n_boot: int = N_BOOTSTRAP,
    seed: int = SEED,
) -> pd.DataFrame:
    """Selection minus baseline: mean per-SKU difference with a 95 % bootstrap CI over SKUs.

    Rows are paired by SKU, cutoff and horizon; each SKU contributes its mean difference,
    overall and within each group (a SKU can change group between cutoffs).
    """
    keys = ["sku_id", "cutoff", "h"]
    chosen = apply_selection(scored, selection).set_index(keys)
    base = scored[scored["method"] == BASELINE].set_index(keys)
    pair = pd.DataFrame(
        {"diff": chosen[metric] - base[metric], "base": base[metric], "group": base["group"]}
    ).dropna(subset=["diff"])
    rng = np.random.default_rng(seed)
    rows = {}
    for name, part in [("all", pair), *pair.groupby("group")]:
        per_sku = part.groupby(level="sku_id")[["diff", "base"]].mean()
        d = per_sku["diff"].to_numpy()
        boot = d[rng.integers(0, len(d), (n_boot, len(d)))].mean(axis=1)
        lo, hi = np.quantile(boot, [0.025, 0.975])
        rows[name] = {
            "skus": len(d),
            "mean_diff": d.mean(),
            "ci_low": lo,
            "ci_high": hi,
            "relative": d.mean() / per_sku["base"].mean(),
        }
    return pd.DataFrame(rows).T.astype({"skus": int})


def _fmt_boot(table: pd.DataFrame) -> pd.DataFrame:
    """Fixed decimals for the bootstrap table (differences are small)."""
    out = table[["skus"]].copy()
    for col in ("mean_diff", "ci_low", "ci_high"):
        out[col] = table[col].map(lambda v: f"{v:+.4f}")
    out["relative"] = table["relative"].map(lambda v: f"{v:+.1%}")
    return out


def _pct_change(new: float, old: float) -> str:
    return f"{(new - old) / old:+.1%}" if old else "n/a"


def report(
    scored: pd.DataFrame,
    roles: dict[str, str],
    selection: pd.Series,
    single: str,
    deployed: pd.Series,
    final: pd.DataFrame,
) -> str:
    """Markdown backtest report."""
    sel_rows = scored[scored["cutoff"].map(roles) == "selection"]
    ev_rows = scored[scored["cutoff"].map(roles) == "evaluation"]
    by_role = {
        r: [c for c, v in roles.items() if v == r]
        for r in ("calibration", "selection", "evaluation")
    }
    sel_table = summarize(sel_rows, ["method", "group"])["pinball"].unstack("group")
    sel_table = sel_table.reindex(columns=list(GROUPS)).assign(
        all=summarize(sel_rows, ["method"])["pinball"]
    )
    choice = pd.DataFrame({"selected": selection, "deployed (12 windows)": deployed}).reindex(
        GROUPS
    )
    ev = strategies(ev_rows, selection, single)
    base = ev.loc[f"baseline ({BASELINE}(12))"]
    pcs = ev.loc["per-class selection"]
    per_group = (
        pd.concat(
            {
                "per-class selection": summarize(apply_selection(ev_rows, selection), ["group"]),
                "baseline": summarize(ev_rows[ev_rows["method"] == BASELINE], ["group"]),
            }
        )
        .reorder_levels([1, 0])
        .sort_index()
    )
    per_group.index = [f"{g} · {s}" for g, s in per_group.index]
    span = lambda cs: f"{min(cs)} to {max(cs)} ({len(cs)})"  # noqa: E731
    out = [
        "# Forecast backtest",
        "",
        "Generated by `make train evaluate` (`src/parts_planner/forecast.py`, "
        "`evaluation.py`). Do not edit by hand.",
        "",
        f"- Data: Car Parts, {scored['sku_id'].nunique()} SKUs. Rolling origin, step 1 month, "
        f"horizons 1-{int(scored['h'].max())}; each fit uses months up to its cutoff only.",
        f"- Cutoffs: calibration {span(by_role['calibration'])}, selection "
        f"{span(by_role['selection'])}, evaluation {span(by_role['evaluation'])}.",
        f"- Methods (statsforecast): {', '.join(METHODS)}; baseline {BASELINE}(12). "
        "Forecasts are clipped at 0.",
        f"- Intervals ({', '.join(f'{lv} %' for lv in LEVELS)}): split-conformal on signed "
        "residuals scaled by the MASE scale, pooled by method, horizon and demand-class group, "
        "using only forecasts whose month is on or before the cutoff.",
        "- Groups (classified at each cutoff, `classify.py`): intermittent (+ smooth), lumpy "
        "(+ erratic), inactive (+ insufficient history).",
        "- Metrics, scaled by the in-sample mean absolute monthly change: MASE, bias "
        "(forecast - actual; > 0 over-forecasts), pinball averaged over quantiles "
        f"{', '.join(f'{q:g}' for q in QUANTILES)}, and interval coverage. Rows with a zero "
        "scale are excluded.",
        "- Selection criterion (fixed before the first run): lowest mean scaled pinball on the "
        "selection windows, ties broken by MASE. MASE alone rewards forecasts near zero on "
        "intermittent demand.",
        "",
        "## Result on the evaluation windows",
        "",
        "- Per-class selection vs baseline: pinball "
        f"{_pct_change(pcs['pinball'], base['pinball'])}, "
        f"MASE {_pct_change(pcs['mase'], base['mase'])}, bias {pcs['bias']:+.3f} vs "
        f"{base['bias']:+.3f}.",
        f"- 80 % interval coverage: {pcs['cov80']:.1%} (selection) vs {base['cov80']:.1%} "
        f"(baseline); 95 %: {pcs['cov95']:.1%} vs {base['cov95']:.1%}.",
        "",
        md_table(ev, "strategy"),
        "",
        "By group:",
        "",
        md_table(per_group, "group · strategy"),
        "",
        f"Paired difference, per-class selection minus baseline (per-SKU means, {N_BOOTSTRAP} "
        f"bootstrap resamples of SKUs, seed {SEED}; negative = selection better). A CI that "
        "contains 0 means no detectable difference.",
        "",
        "Scaled pinball:",
        "",
        md_table(_fmt_boot(paired_bootstrap(ev_rows, selection, "pinball_s")), "group"),
        "",
        "MASE:",
        "",
        md_table(_fmt_boot(paired_bootstrap(ev_rows, selection, "ae_s")), "group"),
        "",
        "## Selection (selection windows)",
        "",
        "Mean scaled pinball by method and group:",
        "",
        md_table(sel_table, "method"),
        "",
        md_table(choice, "group"),
        "",
        "The deployed choice re-runs the same rule on the selection and evaluation windows "
        "together; the evaluation above is the out-of-sample estimate of the rule.",
        "",
        "## Deployed forecasts",
        "",
        f"`data/processed/{FORECASTS_FILE}`: {final['sku_id'].nunique()} SKUs x "
        f"{final['h'].nunique()} months from {final['period'].min()} to "
        f"{final['period'].max()}, method by group as deployed above.",
        "",
        "## Limitations",
        "",
        "- 51 monthly observations per SKU (1998-2002): few windows and short calibration pools.",
        "- Smoothing parameters of Croston and TSB are fixed (0.1); AutoETS is non-seasonal.",
        "- Pooled intervals assume SKUs of a group share the shape of their scaled errors.",
        "",
    ]
    return "\n".join(out)


def run(processed_dir: Path = PROCESSED, reports_dir: Path = REPORTS) -> Path:
    """Score the backtest, select methods per class and write forecasts and report."""
    demand = DEMAND_SCHEMA.validate(pd.read_parquet(processed_dir / "demand.parquet"))
    master = SKU_MASTER_SCHEMA.validate(pd.read_parquet(processed_dir / "sku_master.parquet"))
    raw = pd.concat(
        [pd.read_parquet(processed_dir / f) for f in (BACKTEST_FILE, FUTURE_FILE)],
        ignore_index=True,
    )
    scored = score(add_intervals(prepare(raw, demand, master)))
    future_cutoff = demand["period"].max()
    past = scored[scored["cutoff"] < future_cutoff]
    roles = window_roles(sorted(past["cutoff"].unique()))
    role = past["cutoff"].map(roles)
    selection = select(past[role == "selection"])
    single = best_single(past[role == "selection"])
    deployed = select(past[role != "calibration"])
    future = scored[scored["cutoff"] == future_cutoff]
    final = apply_selection(future, deployed)
    keep = ["sku_id", "cutoff", "period", "h", "method", "demand_class", "group", "yhat"]
    final = final[keep + [qcol(t) for t in QUANTILES]].reset_index(drop=True)
    final.to_parquet(processed_dir / FORECASTS_FILE, index=False)
    past.to_parquet(processed_dir / SCORED_FILE, index=False)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out = reports_dir / "forecast_backtest.md"
    text = report(past, roles, selection, single, deployed, final)
    out.write_text(text, encoding="utf-8", newline="\n")
    log.info(
        "selection %s; deployed %s; wrote %s", selection.to_dict(), deployed.to_dict(), out.name
    )
    return out
