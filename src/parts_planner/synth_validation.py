"""Validate synthetic demand against the real data: KS tests and forecast-ranking consistency."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd
from scipy import stats as sps

from parts_planner.intermittency import demand_matrix, demand_sizes, series_stats
from parts_planner.numpy_methods import ALPHA, BETA, METHODS, mase_last_months

if TYPE_CHECKING:
    from parts_planner.synth import Calibration, SynthConfig

# Acceptance criteria, fixed before the first run.
KS_MAX_D = 0.10
SPEARMAN_MIN = 0.80
KS_STATS = ("adi", "cv2", "zero_share", "size")
N_TEST = 12


def _samples(demand: pd.DataFrame) -> dict[str, np.ndarray]:
    """Per-SKU statistics (NaN dropped) and pooled non-zero sizes."""
    s = series_stats(demand)
    out = {k: s[k].dropna().to_numpy() for k in ("adi", "cv2", "zero_share")}
    out["size"] = demand_sizes(demand).astype(float)
    return out


def ks_table(real: pd.DataFrame, synthetic: pd.DataFrame) -> pd.DataFrame:
    """Two-sample KS test per statistic (real vs synthetic)."""
    a, b = _samples(real), _samples(synthetic)
    rows = []
    for k in KS_STATS:
        res = sps.ks_2samp(a[k], b[k])
        rows.append(
            {
                "statistic": k,
                "n_real": len(a[k]),
                "n_synthetic": len(b[k]),
                "D": float(res.statistic),
                "p_value": float(res.pvalue),
                "pass": bool(res.statistic <= KS_MAX_D),
            }
        )
    return pd.DataFrame(rows)


def method_scores(demand: pd.DataFrame, n_test: int = N_TEST) -> pd.DataFrame:
    """Mean one-step-ahead MASE per method over the last n_test months (same series set)."""
    _, _, y = demand_matrix(demand)
    scores = {name: mase_last_months(y, fn(y), n_test=n_test) for name, fn in METHODS.items()}
    table = pd.DataFrame(scores)
    table = table.dropna()  # keep series eligible for every method
    return pd.DataFrame({"mean_mase": table.mean(), "n_series": len(table)})


def ranking_consistency(
    real: pd.DataFrame, synthetic: pd.DataFrame
) -> tuple[pd.DataFrame, float, tuple[int, int]]:
    """Mean MASE and rank per method on both datasets, Spearman rho and series counts."""
    r, s = method_scores(real), method_scores(synthetic)
    table = pd.DataFrame(
        {
            "real_mase": r["mean_mase"],
            "real_rank": r["mean_mase"].rank().astype(int),
            "synthetic_mase": s["mean_mase"],
            "synthetic_rank": s["mean_mase"].rank().astype(int),
        }
    )
    rho = float(sps.spearmanr(table["real_mase"], table["synthetic_mase"]).statistic)
    return table, rho, (int(r["n_series"].iat[0]), int(s["n_series"].iat[0]))


def yearly_occurrence(demand: pd.DataFrame) -> pd.Series:
    """Share of observed SKU-months with demand, by calendar year."""
    year = demand["period"].str[:4].astype(int)
    return (demand["qty"] > 0).groupby(year).mean()


def quantiles(demand: pd.DataFrame) -> pd.DataFrame:
    """p5, p25, p50, p75 and p95 of each validated statistic."""
    qs = [0.05, 0.25, 0.5, 0.75, 0.95]
    samples = _samples(demand)
    return pd.DataFrame({k: np.quantile(samples[k], qs) for k in KS_STATS}, index=qs).T


def _fmt(value: object) -> str:
    if isinstance(value, bool | np.bool_):
        return "yes" if value else "**no**"
    if isinstance(value, float | np.floating):
        return f"{value:.3g}" if abs(value) < 1e-3 and value != 0 else f"{value:.3f}"
    return str(value)


def md_table(df: pd.DataFrame, index_name: str | None = None) -> str:
    """Render a DataFrame as a GitHub Markdown table (no extra dependency)."""
    cols = ([index_name] if index_name else []) + [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for idx, row in df.astype(object).iterrows():  # keep ints as ints
        cells = ([str(idx)] if index_name else []) + [_fmt(v) for v in row.tolist()]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def validation_report(
    real: pd.DataFrame,
    synthetic: dict[str, pd.DataFrame],
    cfg: SynthConfig,
    seed: int,
    calibration: Calibration,
) -> str:
    """Markdown report comparing each synthetic dataset with the real one."""
    main_name = next(iter(synthetic))
    main = synthetic[main_name]
    ks = {name: ks_table(real, df) for name, df in synthetic.items()}
    ranks = {name: ranking_consistency(real, df) for name, df in synthetic.items()}
    occ = pd.DataFrame(
        {"real": yearly_occurrence(real)} | {n: yearly_occurrence(d) for n, d in synthetic.items()}
    )
    quant = pd.concat({"real": quantiles(real), main_name: quantiles(main)}, axis=1)
    quant.columns = [f"{src} p{int(q * 100)}" for src, q in quant.columns]
    ks_ok = bool(ks[main_name]["pass"].all())
    rho = ranks[main_name][1]
    out = [
        "# Synthetic data validation",
        "",
        "Generated by `make data` (`src/parts_planner/synth_validation.py`). Do not edit by hand.",
        "",
        f"- Real data: Car Parts, {real['sku_id'].nunique()} SKUs, "
        f"{real['period'].min()} to {real['period'].max()}.",
        f"- Synthetic data: seed {seed}; `{main_name}` is the default generator "
        "(written to `data/processed/synthetic_demand.parquet`); the others are comparisons.",
        "- Criteria (fixed before the first run): two-sample KS statistic "
        f"D ≤ {KS_MAX_D} for every statistic, and Spearman ρ ≥ {SPEARMAN_MIN} between the "
        "mean MASE of the forecasting methods on real and synthetic data.",
        "- With thousands of observations KS p-values reject even small differences, so the "
        "criterion is on D (effect size); p-values are shown for completeness. Sizes are "
        "discrete, so their KS p-values are approximate.",
        "",
        "## Verdict",
        "",
        f"- Distribution match (`{main_name}`): {'pass' if ks_ok else '**fail**'} "
        f"(max D = {ks[main_name]['D'].max():.3f}).",
        f"- Ranking consistency (`{main_name}`): {'pass' if rho >= SPEARMAN_MIN else '**fail**'} "
        f"(Spearman ρ = {rho:.3f}).",
        "",
        "## 1. Distribution match (two-sample KS)",
        "",
        "Statistics per SKU over its observed months: ADI (mean interval between demands), "
        "CV² of non-zero sizes (SKUs with ≥ 2 demands), zero share; `size` pools all "
        "non-zero monthly quantities.",
    ]
    for name, table in ks.items():
        out += ["", f"**{name}**", "", md_table(table.set_index("statistic"), "statistic")]
    out += [
        "",
        f"Quantiles, real vs `{main_name}`:",
        "",
        md_table(quant, "statistic"),
        "",
        "## 2. Forecast-method ranking",
        "",
        f"One-step-ahead MASE over the last {N_TEST} months (rolling origin, fixed smoothing "
        f"α = {ALPHA}, β = {BETA}, NumPy implementations in `numpy_methods.py`). Series need "
        "≥ 12 training months and a non-zero naive scale. Rank 1 = lowest mean MASE.",
    ]
    for name, (table, rho_n, (n_real, n_syn)) in ranks.items():
        out += [
            "",
            f"**{name}** (series: {n_real} real, {n_syn} synthetic; Spearman ρ = {rho_n:.3f})",
            "",
            md_table(table, "method"),
        ]
    main_table = ranks[main_name][0]
    lower = int((main_table["synthetic_mase"] < main_table["real_mase"]).sum())
    out += [
        "",
        f"Mean MASE on `{main_name}` is lower than on real data for {lower} of "
        f"{len(main_table)} methods: the criterion compares rankings, not error levels.",
    ]
    out += [
        "",
        "## 3. Phenomena: share of SKU-months with demand, by year",
        "",
        md_table(occ, "year"),
        "",
        "## Size model",
        "",
        "Sizes are 1 + X with X negative binomial (Poisson or binomial when the target "
        "variance is at or below the mean). The per-SKU mean size is bootstrapped; the "
        "variance follows a law fitted on decile means of the Car Parts sample variances: "
        f"Var(size) = {calibration.var_coef:.3f} · (mean size - 1)^{calibration.var_exp:.3f}. "
        "The ablation above re-uses each SKU's own measured CV² instead: that CV² already "
        "contains sampling noise and re-sampling adds it again, which the KS test on CV² "
        "detects.",
        "",
        "## Generator settings",
        "",
        md_table(pd.DataFrame({"value": {k: str(v) for k, v in asdict(cfg).items()}}), "setting"),
        "",
        "## Limitations",
        "",
        f"- Per-SKU parameters are bootstrapped from {real['sku_id'].nunique()} real SKUs "
        f"({real['period'].min()} to {real['period'].max()}): the synthetic "
        "data cannot be more diverse than that catalogue, beyond the added jitter.",
        "- Phenomena shares and shapes (seasonality, obsolescence, new SKUs, campaigns) are "
        "assumptions; only their aggregate effect is compared (section 3).",
        "- The SKU master (cost, criticality, lead time, MOQ) has no public source and is not "
        "validated here: decisions that depend on it are shown with sensitivity analysis.",
        "",
    ]
    return "\n".join(out)
