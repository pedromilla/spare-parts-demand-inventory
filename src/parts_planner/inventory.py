"""Inventory policy per SKU: Monte Carlo search vs the normal safety-stock baseline.

For each SKU, demand is bootstrapped from its last `history_months` monthly values and lead
times are lognormal (SKU master mean and CV). A grid of (R, S) and (s, S) levels is
simulated with common random numbers; the recommended policy is the cheapest one (holding +
stockout) whose fill rate meets the SKU's target. The baseline is the textbook reorder
point mu_LT + z * sigma_LT under a normal approximation, with z from the same target.

Costs are linear in simulated quantities (average stock, lost units), so cost assumptions
can be changed without re-simulating (sensitivity analysis).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED, REPORTS, SEED
from parts_planner.distributions import fit_variance_law, lognormal_params, sample_sizes
from parts_planner.intermittency import demand_matrix, stats_from_matrix
from parts_planner.simulate import MONTH_DAYS, simulate

log = logging.getLogger(__name__)

POLICY_FILE = "policy.parquet"
GRID_FILE = "policy_grid.parquet"
FRONTIER_FILE = "frontier.parquet"
OOS_FILE = "frontier_out_of_sample.parquet"


@dataclass(frozen=True)
class InventoryConfig:
    """Simulation settings and cost assumptions (fixed before the first run)."""

    holding_rate: float = 0.25  # per year, as a share of unit cost
    penalty_mult: dict[str, float] = field(
        default_factory=lambda: {"A": 3.0, "B": 1.0, "C": 0.25}
    )  # stockout cost per lost unit, as a multiple of unit cost
    targets: dict[str, float] = field(default_factory=lambda: {"A": 0.98, "B": 0.95, "C": 0.90})
    history_months: int = 24
    demand_model: str = "bootstrap"  # "bootstrap" or "parametric" (see draws)
    candidate_models: tuple[str, ...] = ("bootstrap", "parametric")
    reps: int = 50
    months: int = 24
    warmup: int = 3
    grid_size: int = 12
    lead_time_cap: float = 3.0  # lead-time draws clipped to [1 day, cap x mean]
    frontier_targets: tuple[float, ...] = (0.80, 0.85, 0.90, 0.93, 0.95, 0.97, 0.98, 0.99)
    selection_as_of: str = "1999-12"  # demand model chosen on the replay of 2000
    validation_as_of: str = "2000-12"  # reported out-of-sample check: 2001-01 to the end
    chunk_skus: int = 250


def history(demand: pd.DataFrame, as_of: str, months: int) -> tuple[np.ndarray, np.ndarray]:
    """SKU ids and their last `months` monthly values up to as_of (NaN = no row)."""
    ids, _, y = demand_matrix(demand[demand["period"] <= as_of])
    return ids.astype(str), y[:, -months:]


def draws(
    hist: np.ndarray,
    lt_mean: np.ndarray,
    lt_cv: np.ndarray,
    reps: int,
    n_months: int,
    rng: np.random.Generator,
    lead_time_cap: float = 3.0,
    model: str = "bootstrap",
    size_law: tuple[float, float] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Monthly demand, demand day and lead times, shape (n, reps, n_months).

    bootstrap: resample the SKU's observed months (never exceeds the observed maximum).
    parametric: Bernoulli occurrence at the observed rate, size 1 + X with the observed mean
    and the pooled variance-mean law `size_law` (as in the synthetic generator), which has
    an unbounded right tail.
    """
    n = hist.shape[0]
    count = (~np.isnan(hist)).sum(axis=1)
    if model == "bootstrap":
        order = np.argsort(np.isnan(hist), axis=1, kind="stable")  # observed months first
        values = np.take_along_axis(np.nan_to_num(hist), order, axis=1)
        pick = np.floor(rng.random((n, reps, n_months)) * np.maximum(count, 1)[:, None, None])
        demand = np.take_along_axis(values[:, None, :].repeat(reps, 1), pick.astype(int), axis=2)
    elif model == "parametric":
        if size_law is None:
            raise ValueError("the parametric model needs size_law")
        y = np.nan_to_num(hist)
        k = (y > 0).sum(axis=1)
        rate = k / np.maximum(count, 1)
        mean_size = np.where(k > 0, y.sum(axis=1) / np.maximum(k, 1), 1.0)
        a, b = size_law
        cv2 = a * np.maximum(mean_size - 1, 0) ** b / mean_size**2
        sizes = sample_sizes(mean_size, cv2, reps * n_months, rng).reshape(n, reps, n_months)
        demand = sizes * (rng.random((n, reps, n_months)) < rate[:, None, None])
    else:
        raise ValueError(f"unknown demand model {model!r}")
    demand[count == 0] = 0.0
    day = rng.uniform(0.0, MONTH_DAYS, (n, reps, n_months))
    mu, sigma = lognormal_params(lt_mean, lt_cv)
    lead = rng.lognormal(mu[:, None, None], sigma[:, None, None], (n, reps, n_months))
    lead = np.clip(lead, 1.0, lead_time_cap * lt_mean[:, None, None])
    return demand, day, lead


def grid_levels(hist: np.ndarray, master: pd.DataFrame, size: int) -> np.ndarray:
    """Candidate stock levels 0, step, 2*step, ... per SKU (size levels)."""
    with np.errstate(invalid="ignore"):
        mean = np.nan_to_num(np.nanmean(hist, axis=1))
        peak = np.nan_to_num(np.nanmax(hist, axis=1))
    lt = master["lead_time_mean_d"].to_numpy() * (1 + 2 * master["lead_time_cv"].to_numpy())
    top = np.ceil(mean * (lt / MONTH_DAYS + 1) + 2 * peak) + master["moq"].to_numpy()
    step = np.maximum(1, np.ceil(top / (size - 1)))
    return step[:, None] * np.arange(size)[None, :]


def _aggregate(res, shape: tuple[int, int, int], days: float) -> dict[str, np.ndarray]:
    """Sum runs over replicates and convert to per-year averages, shape (n, levels)."""
    n, reps, g = shape
    keys = ("demand", "lost", "orders")
    total = {k: getattr(res, k).reshape(n, reps, g).sum(axis=1) for k in keys}
    years = reps * days / 360.0
    on_hand = res.on_hand_days.reshape(n, reps, g).sum(axis=1) / (reps * days)
    demand_yr, lost_yr = total["demand"] / years, total["lost"] / years
    with np.errstate(invalid="ignore", divide="ignore"):
        fill = np.where(total["demand"] > 0, 1 - total["lost"] / total["demand"], 1.0)
    return {
        "on_hand_avg": on_hand,
        "demand_yr": demand_yr,
        "lost_yr": lost_yr,
        "orders_yr": total["orders"] / years,
        "fill": fill,
    }


def _run_block(policy, levels, moq, demand, day, lead, warmup) -> dict[str, np.ndarray]:
    """Simulate every (SKU, replicate, level) of a chunk with common random numbers."""
    n, reps, months = demand.shape
    g = levels.shape[1]

    def expand(a: np.ndarray) -> np.ndarray:
        return np.broadcast_to(a[:, :, None, :], (n, reps, g, months)).reshape(-1, months)

    lv = np.broadcast_to(levels[:, None, :], (n, reps, g)).reshape(-1)
    mq = np.broadcast_to(moq[:, None, None], (n, reps, g)).reshape(-1)
    res = simulate(policy, lv, mq, expand(demand), expand(day), expand(lead), warmup)
    return _aggregate(res, (n, reps, g), res.days)


def simulate_levels(
    hist: np.ndarray,
    master: pd.DataFrame,
    blocks: dict[str, tuple[str, np.ndarray]],
    cfg: InventoryConfig,
    seed: int,
    replay: np.ndarray | None = None,
) -> pd.DataFrame:
    """Simulate named level blocks {kind: (policy, levels (n, g))} for every SKU.

    With `replay`, demand is that fixed matrix (n, months) instead of the demand model,
    there is no warm-up and only demand days and lead times are random.
    """
    n = len(master)
    rows = []
    size_law = None
    if cfg.demand_model == "parametric":
        size_law = fit_variance_law(stats_from_matrix(hist))
    children = np.random.SeedSequence(seed).spawn(int(np.ceil(n / cfg.chunk_skus)))
    for i, start in enumerate(range(0, n, cfg.chunk_skus)):
        sl = slice(start, min(start + cfg.chunk_skus, n))
        part = master.iloc[sl]
        rng = np.random.default_rng(children[i])
        months = cfg.months + cfg.warmup if replay is None else replay.shape[1]
        demand, day, lead = draws(
            hist[sl],
            part["lead_time_mean_d"].to_numpy(),
            part["lead_time_cv"].to_numpy(),
            cfg.reps,
            months,
            rng,
            cfg.lead_time_cap,
            cfg.demand_model,
            size_law,
        )
        warmup = cfg.warmup
        if replay is not None:
            demand = np.broadcast_to(replay[sl][:, None, :], demand.shape).copy()
            warmup = 0
        moq = part["moq"].to_numpy(dtype=float)
        for kind, (policy, levels) in blocks.items():
            out = _run_block(policy, levels[sl], moq, demand, day, lead, warmup)
            g = levels.shape[1]
            frame = pd.DataFrame({k: v.reshape(-1) for k, v in out.items()})
            frame.insert(0, "level", levels[sl].reshape(-1))
            frame.insert(0, "policy", policy)
            frame.insert(0, "kind", kind)
            frame.insert(0, "sku_id", np.repeat(part["sku_id"].to_numpy(), g))
            rows.append(frame)
    return pd.concat(rows, ignore_index=True)


def normal_reorder_point(hist: np.ndarray, master: pd.DataFrame, target: np.ndarray) -> np.ndarray:
    """Baseline s: order when IP < mu_LT + z * sigma_LT (normal lead-time demand)."""
    with np.errstate(invalid="ignore"):
        mean_m = np.nan_to_num(np.nanmean(hist, axis=1))
        var_m = np.nan_to_num(np.nanvar(hist, axis=1, ddof=1))
    lt = master["lead_time_mean_d"].to_numpy()
    lt_sd = master["lead_time_cv"].to_numpy() * lt
    mean_d, var_d = mean_m / MONTH_DAYS, var_m / MONTH_DAYS
    mu = mean_d * lt
    sigma = np.sqrt(lt * var_d + mean_d**2 * lt_sd**2)
    z = np.array([NormalDist().inv_cdf(float(p)) for p in np.ravel(target)])
    rop = mu + z.reshape(np.shape(target)) * sigma
    return np.where(mean_m > 0, np.ceil(rop) - 1, -1.0)


def add_costs(
    stats: pd.DataFrame,
    master: pd.DataFrame,
    cfg: InventoryConfig,
    holding_mult: float = 1.0,
    penalty_mult: float = 1.0,
) -> pd.DataFrame:
    """Yearly holding, stockout and total cost per row (linear in simulated quantities)."""
    m = master.set_index("sku_id").loc[stats["sku_id"]]
    cost = m["unit_cost"].to_numpy()
    penalty = m["criticality"].map(cfg.penalty_mult).to_numpy() * penalty_mult
    out = stats.assign(
        inventory_value=cost * stats["on_hand_avg"].to_numpy(),
        holding_cost=cfg.holding_rate * holding_mult * cost * stats["on_hand_avg"].to_numpy(),
        stockout_cost=penalty * cost * stats["lost_yr"].to_numpy(),
    )
    return out.assign(total_cost=out["holding_cost"] + out["stockout_cost"])


def choose(costed: pd.DataFrame, target: pd.Series) -> pd.DataFrame:
    """Cheapest row per SKU with fill >= target; if none, the highest fill (then cheapest)."""
    df = costed.assign(target=costed["sku_id"].map(target))
    df = df.assign(met=df["fill"] >= df["target"] - 1e-12)
    df = df.sort_values(
        ["sku_id", "met", "total_cost", "fill", "on_hand_avg"],
        ascending=[True, False, True, False, True],
    )
    met_any = df.groupby("sku_id")["met"].transform("any")
    fallback = df[~met_any].sort_values(
        ["sku_id", "fill", "total_cost"], ascending=[True, False, True]
    )
    best = pd.concat([df[met_any].groupby("sku_id").head(1), fallback.groupby("sku_id").head(1)])
    return best.set_index("sku_id").loc[target.index].rename_axis("sku_id").reset_index()


def totals(rows: pd.DataFrame) -> pd.Series:
    """Portfolio totals: costs per year, inventory value and aggregate fill rate."""
    demand = rows["demand_yr"].sum()
    return pd.Series(
        {
            "total_cost": rows["total_cost"].sum(),
            "holding_cost": rows["holding_cost"].sum(),
            "stockout_cost": rows["stockout_cost"].sum(),
            "inventory_value": rows["inventory_value"].sum(),
            "fill": 1 - rows["lost_yr"].sum() / demand if demand > 0 else 1.0,
            "target_met": rows["fill"].ge(rows["target"] - 1e-12).mean(),
        }
    )


def run_study(
    demand: pd.DataFrame,
    master_all: pd.DataFrame,
    as_of: str,
    cfg: InventoryConfig,
    seed: int,
    frontier_targets: tuple[float, ...] = (),
) -> dict:
    """Grid + baselines for every SKU using history up to as_of."""
    ids, hist = history(demand, as_of, cfg.history_months)
    master = master_all.set_index("sku_id").loc[ids].reset_index()
    levels = grid_levels(hist, master, cfg.grid_size)
    target = pd.Series(master["criticality"].map(cfg.targets).to_numpy(), index=ids)
    blocks = {"grid_RS": ("RS", levels), "grid_sS": ("sS", levels - 1)}
    blocks["baseline"] = ("sS", normal_reorder_point(hist, master, target.to_numpy())[:, None])
    for t in frontier_targets:
        s = normal_reorder_point(hist, master, np.full(len(ids), t))
        blocks[f"baseline@{t:g}"] = ("sS", s[:, None])
    stats = simulate_levels(hist, master, blocks, cfg, seed)
    costed = add_costs(stats, master, cfg)
    grid = costed[costed["kind"].str.startswith("grid")]
    best = choose(grid, target)
    base = costed[costed["kind"] == "baseline"].assign(target=target.to_numpy())
    top = pd.Series(levels[:, -1], index=ids)
    best = best.assign(
        at_grid_top=np.where(best["policy"] == "RS", best["level"], best["level"] + 1)
        >= best["sku_id"].map(top).to_numpy()
    )
    return {
        "ids": ids,
        "hist": hist,
        "master": master,
        "stats": stats,
        "grid": grid,
        "best": best,
        "base": base,
        "target": target,
        "costed": costed,
        "blocks": blocks,
        "as_of": as_of,
    }


def frontier(study: dict, cfg: InventoryConfig) -> pd.DataFrame:
    """Portfolio cost and fill per global target: optimised vs normal baseline."""
    rows = []
    for t in cfg.frontier_targets:
        target = pd.Series(t, index=study["ids"])
        opt = choose(study["grid"], target)
        base = study["costed"][study["costed"]["kind"] == f"baseline@{t:g}"].assign(target=t)
        for name, part in (("optimised", opt), ("normal baseline", base)):
            rows.append(totals(part).rename(None).to_frame().T.assign(target=t, strategy=name))
    out = pd.concat(rows, ignore_index=True)
    return out[["target", "strategy", *[c for c in out.columns if c not in ("target", "strategy")]]]


def sensitivity(study: dict, cfg: InventoryConfig) -> pd.DataFrame:
    """Re-cost (no re-simulation) with holding and stockout costs halved or doubled."""
    rows = []
    stats = study["stats"]
    grid_stats = stats[stats["kind"].str.startswith("grid")]
    base_stats = stats[stats["kind"] == "baseline"]
    for hm in (0.5, 1.0, 2.0):
        for pm in (0.5, 1.0, 2.0):
            best = choose(add_costs(grid_stats, study["master"], cfg, hm, pm), study["target"])
            base = add_costs(base_stats, study["master"], cfg, hm, pm).assign(
                target=study["target"].to_numpy()
            )
            o, b = totals(best), totals(base)
            rows.append(
                {
                    "holding x": hm,
                    "stockout x": pm,
                    "optimised cost": o["total_cost"],
                    "baseline cost": b["total_cost"],
                    "saving": 1 - o["total_cost"] / b["total_cost"],
                    "optimised fill": o["fill"],
                    "baseline fill": b["fill"],
                }
            )
    return pd.DataFrame(rows)


def replay_all(
    study: dict, demand: pd.DataFrame, cfg: InventoryConfig, seed: int, until: str | None = None
) -> tuple[pd.DataFrame, list[str], pd.Series]:
    """Run every simulated level of a study on the real demand in (as_of, until].

    Returns the costed rows, the replayed months and each SKU's largest real month.
    """
    later = demand[demand["period"] > study["as_of"]]
    if until is not None:
        later = later[later["period"] <= until]
    ids, _, actual = demand_matrix(later)
    order = pd.Index(ids.astype(str)).get_indexer(study["ids"])
    if (order < 0).any():
        raise ValueError("some SKUs have no demand rows after as_of")
    actual = np.nan_to_num(actual[order])
    stats = simulate_levels(
        study["hist"], study["master"], study["blocks"], cfg, seed, replay=actual
    )
    peak = pd.Series(actual.max(axis=1), index=study["ids"])
    return add_costs(stats, study["master"], cfg), sorted(later["period"].unique()), peak


def out_of_sample(study: dict, real: pd.DataFrame, cfg: InventoryConfig) -> pd.DataFrame:
    """Choose on the simulation, then score the same policies on real demand.

    One row per (target, strategy): fill and cost on the simulation and on real demand, over
    SKUs with demand in the history window. SKUs without it get no stock under both
    strategies (a new part needs initial provisioning, out of scope); see `new_sku_share`.
    """
    key = ["sku_id", "kind", "level"]
    ids = study["ids"]
    active = set(ids[np.nansum(study["hist"], axis=1) > 0])
    targets = [("by criticality", study["target"], "baseline")]
    targets += [
        (f"{t:g}", pd.Series(t, index=ids), f"baseline@{t:g}") for t in cfg.frontier_targets
    ]
    sim_all = study["costed"]
    rows = []
    for name, target, base_kind in targets:
        chosen = choose(study["grid"], target)
        parts = {
            "optimised": (chosen, real.merge(chosen[key], on=key)),
            "normal baseline": (
                sim_all[sim_all["kind"] == base_kind],
                real[real["kind"] == base_kind],
            ),
        }
        for strategy, (sim, rl) in parts.items():
            sim = sim[sim["sku_id"].isin(active)].assign(target=sim["sku_id"].map(target))
            rl = rl[rl["sku_id"].isin(active)].assign(target=rl["sku_id"].map(target))
            s, r = totals(sim), totals(rl)
            rows.append(
                {
                    "target": name,
                    "strategy": strategy,
                    "simulated fill": s["fill"],
                    "real fill": r["fill"],
                    "real target_met": r["target_met"],
                    "real total_cost": r["total_cost"],
                    "real stockout_cost": r["stockout_cost"],
                    "real inventory_value": r["inventory_value"],
                }
            )
    return pd.DataFrame(rows)


def new_sku_share(study: dict, real: pd.DataFrame) -> tuple[int, float]:
    """SKUs with no demand in the history window and their share of the real demand."""
    new = set(study["ids"][np.nansum(study["hist"], axis=1) == 0])
    per_sku = real.drop_duplicates("sku_id").set_index("sku_id")["demand_yr"]
    return len(new), float(per_sku[per_sku.index.isin(new)].sum() / per_sku.sum())


def validate(
    demand: pd.DataFrame,
    master: pd.DataFrame,
    as_of: str,
    cfg: InventoryConfig,
    seed: int,
    until: str | None = None,
) -> dict:
    """Out-of-sample table for one cut-off and one demand model."""
    study = run_study(demand, master, as_of, cfg, seed, cfg.frontier_targets)
    real, months, peak = replay_all(study, demand, cfg, seed + 1, until)
    n_new, share = new_sku_share(study, real)
    # share of the lost units (criticality targets) from SKUs whose real demand exceeded
    # every month of their history
    chosen = choose(study["grid"], study["target"])
    rows = real.merge(chosen[["sku_id", "kind", "level"]], on=["sku_id", "kind", "level"])
    hist_max = pd.Series(np.nanmax(np.nan_to_num(study["hist"]), axis=1), index=study["ids"])
    above = rows["sku_id"].map(peak) > rows["sku_id"].map(hist_max)
    lost = rows["lost_yr"].sum()
    beyond = float(rows.loc[above, "lost_yr"].sum() / lost) if lost > 0 else 0.0
    return {
        "table": out_of_sample(study, real, cfg),
        "months": months,
        "new": (n_new, share),
        "beyond_history": beyond,
    }


def matched_fill(table: pd.DataFrame) -> str:
    """Compare at equal real fill: baseline cost (interpolated on its real frontier) at the
    real fill of the optimised policy with the criticality targets."""
    opt = table.set_index(["target", "strategy"]).loc[("by criticality", "optimised")]
    base = table[(table["strategy"] == "normal baseline") & (table["target"] != "by criticality")]
    base = base.sort_values("real fill")
    fill, cost = opt["real fill"], opt["real total_cost"]
    top = base.iloc[-1]
    if fill <= top["real fill"]:
        at = float(np.interp(fill, base["real fill"], base["real total_cost"]))
        return (
            f"at the optimised real fill ({fill:.1%}, cost {cost:,.0f}) the baseline's real "
            f"frontier costs about {at:,.0f} (the optimised policy costs {abs(1 - cost / at):.1%} "
            f"{'less' if cost <= at else 'more'})"
        )
    return (
        f"the baseline does not reach the optimised real fill ({fill:.1%}, cost {cost:,.0f}) "
        f"with any target up to {top['target']}: its best is {top['real fill']:.1%} at "
        f"{top['real total_cost']:,.0f}"
    )


def _money(table: pd.DataFrame) -> pd.DataFrame:
    """Round cost columns and show fills as percentages, for the report."""
    out = table.copy()
    for col in out.columns:
        if "cost" in col or col.endswith("inventory_value"):
            out[col] = out[col].map(lambda v: f"{v:,.0f}")
        elif "fill" in col or col.endswith(("target_met", "saving")):
            out[col] = out[col].map(lambda v: f"{v:.1%}")
    return out


def report(main: dict, front: pd.DataFrame, sens: pd.DataFrame, val: dict, cfg) -> str:
    """Markdown report of the recommended policies, frontier, validation and sensitivity."""
    from parts_planner.markdown import md_table

    best, base = main["best"], main["base"]
    o, b = totals(best), totals(base)
    crit = main["master"].set_index("sku_id")["criticality"]
    by_crit = (
        pd.concat(
            {
                "optimised": best.groupby(best["sku_id"].map(crit)).apply(totals),
                "normal baseline": base.groupby(base["sku_id"].map(crit)).apply(totals),
            }
        )
        .swaplevel()
        .sort_index()
    )
    by_crit.index = [f"{c} · {s}" for c, s in by_crit.index]
    no_stock = ((best["policy"] == "RS") & (best["level"] == 0)) | (
        (best["policy"] == "sS") & (best["level"] < 0)
    )
    mix = pd.Series(
        {
            "(R, S) with stock": int(((best["policy"] == "RS") & ~no_stock).sum()),
            "(s, S) with stock": int(((best["policy"] == "sS") & ~no_stock).sum()),
            "no stock (emergency supply only)": int(no_stock.sum()),
            "target not reachable on the grid": int((~best["met"]).sum()),
            "chosen level at the top of the grid": int(best["at_grid_top"].sum()),
        },
        name="SKUs",
    ).to_frame()
    sel = next(iter(val["selection"].values()))
    sel_months, oos_months = sel["months"], val["oos"]["months"]
    selection = pd.concat(
        {
            m: v["table"][v["table"]["target"] == "by criticality"].set_index("strategy")
            for m, v in val["selection"].items()
        }
    ).drop(columns="target")
    selection.index = [f"{m} · {s}" for m, s in selection.index]
    oos = val["oos"]["table"]
    (sel_new, sel_share), (oos_new, oos_share) = sel["new"], val["oos"]["new"]
    crit_rows = oos[oos["target"] == "by criticality"].set_index("strategy")
    oo, ob = crit_rows.loc["optimised"], crit_rows.loc["normal baseline"]
    model = cfg.demand_model
    boot = val["selection"].get("bootstrap")
    boot_beyond = f"{boot['beyond_history']:.0%}" if boot else "n/a"
    gap = 1 - oo["real total_cost"] / ob["real total_cost"]
    targets = ", ".join(f"{k} {v:.0%}" for k, v in cfg.targets.items())
    penalties = ", ".join(f"{k} {v:g}x" for k, v in cfg.penalty_mult.items())
    out = [
        "# Inventory policy",
        "",
        "Generated by `make evaluate` (`src/parts_planner/inventory.py`, `simulate.py`). "
        "Do not edit by hand. Costs are per year, in the currency units of the synthetic SKU "
        "master.",
        "",
        "## Assumptions",
        "",
        f"- Demand: each SKU's last {cfg.history_months} months, one demand event per month on "
        "a random day; unmet demand is lost (emergency supply). Two demand models: `bootstrap` "
        "(resample the observed months) and `parametric` (Bernoulli occurrence at the observed "
        "rate, size 1 + negative binomial with the observed mean and the pooled variance-mean "
        "law, as in the synthetic generator).",
        "- Lead time: lognormal with the master's mean and CV, clipped to "
        f"[1 day, {cfg.lead_time_cap:g} x mean].",
        f"- Simulation: {cfg.reps} replicates x {cfg.months} months after {cfg.warmup} warm-up "
        "months, common random numbers across policies and levels.",
        f"- Holding cost {cfg.holding_rate:.0%} of unit cost per year; stockout cost per lost "
        f"unit = unit cost x ({penalties}) by criticality. No fixed ordering cost, so the (s, S) "
        "lot is the MOQ.",
        f"- Fill-rate targets by criticality: {targets}. Recommended policy: the cheapest grid "
        f"level ({cfg.grid_size} levels of (R, S) with monthly review and of (s, S)) whose "
        "simulated fill meets the target.",
        "- Baseline: (s, S) with s from the normal approximation of lead-time demand, "
        "mu_LT + z * sigma_LT, z = Phi^-1(target), evaluated with the same simulation.",
        "",
        f"## Demand model selection ({sel_months[0]} to {sel_months[-1]})",
        "",
        "The bootstrap was the first design; the parametric model was added after its first "
        "out-of-sample check, because most lost units came from SKUs whose real monthly demand "
        "exceeded every month in their history, which a bootstrap cannot generate (here: "
        f"{boot_beyond} of the bootstrap policies' lost units). Rule fixed before running the "
        f"parametric model: with history up to {cfg.selection_as_of}, choose "
        "policies with each model, run them on the real demand of the next "
        f"{len(sel_months)} months and keep the model with the lower real total cost under "
        f"the criticality targets. Chosen: **{model}**. {sel_new} SKUs had no demand in "
        f"that window ({sel_share:.1%} of the next months' demand) and are excluded, as below.",
        "",
        *[f"- {m}: {matched_fill(v['table'])}." for m, v in val["selection"].items()],
        "",
        md_table(_money(selection), "model · strategy"),
        "",
        f"## Recommended policies (as of {main['as_of']}, {model} model)",
        "",
        "Simulated with the chosen demand model; the out-of-sample section shows how much of "
        "this holds on real demand.",
        "",
        f"- Total cost: {o['total_cost']:,.0f} (optimised) vs {b['total_cost']:,.0f} (normal "
        f"baseline), saving {1 - o['total_cost'] / b['total_cost']:.1%}.",
        f"- Aggregate fill rate: {o['fill']:.1%} vs {b['fill']:.1%}; SKUs meeting their target: "
        f"{o['target_met']:.1%} vs {b['target_met']:.1%}.",
        f"- Average inventory value: {o['inventory_value']:,.0f} vs {b['inventory_value']:,.0f}.",
        "",
        md_table(_money(pd.DataFrame({"optimised": o, "normal baseline": b}).T), "strategy"),
        "",
        "By criticality:",
        "",
        md_table(_money(by_crit), "criticality · strategy"),
        "",
        md_table(mix, "policy mix"),
        "",
        "## Simulated efficient frontier (same fill-rate target for every SKU)",
        "",
        md_table(_money(front.set_index(["target", "strategy"]).reset_index(level=1)), "target"),
        "",
        f"## Out-of-sample check on real demand ({oos_months[0]} to {oos_months[-1]})",
        "",
        f"Policies chosen with history up to {cfg.validation_as_of} only ({model} model), "
        f"then run on the real monthly demand of the next {len(oos_months)} months (random "
        f"demand days and lead times, {cfg.reps} replicates, no warm-up, starting at the "
        "order-up-to level). The baseline is run the same way. Fill and cost cover SKUs with "
        f"demand in the history window; the other {oos_new} SKUs (new or returning parts, "
        f"{oos_share:.1%} of the real demand) get no stock under both strategies.",
        "",
        f"- Criticality targets: real fill {oo['real fill']:.1%} (simulated "
        f"{oo['simulated fill']:.1%}) vs baseline {ob['real fill']:.1%} (simulated "
        f"{ob['simulated fill']:.1%}); real cost {oo['real total_cost']:,.0f} vs "
        f"{ob['real total_cost']:,.0f} ({abs(gap):.1%} {'lower' if gap >= 0 else 'higher'}).",
        f"- Equal real fill: {matched_fill(oos)}.",
        "- Simulated fill overstates real fill for both strategies (bounded 24-month history, "
        "non-stationary demand): read the real columns below for decisions.",
        "",
        md_table(_money(oos.set_index("target")), "target"),
        "",
        "## Sensitivity to the synthetic costs (re-costing, no re-simulation)",
        "",
        md_table(_money(sens.set_index("holding x")), "holding x"),
        "",
        "## Limitations",
        "",
        "- Unit costs, criticality, lead times and MOQ are synthetic (assumed distributions).",
        f"- Both demand models assume the last {cfg.history_months} months repeat: it misses "
        "trends and SKUs that return after a quiet period (SKUs with no demand in the window "
        "get no stock); the out-of-sample section measures the combined effect.",
        "- One demand event per month is the finest resolution the monthly data supports.",
        "",
    ]
    return "\n".join(out)


def run(
    processed_dir: Path = PROCESSED,
    reports_dir: Path = REPORTS,
    cfg: InventoryConfig | None = None,
    seed: int = SEED,
) -> Path:
    """Recommend a policy per SKU, build the frontier, validate and write the report."""
    from parts_planner.schemas import DEMAND_SCHEMA, SKU_MASTER_SCHEMA

    cfg = cfg or InventoryConfig()
    demand = DEMAND_SCHEMA.validate(pd.read_parquet(processed_dir / "demand.parquet"))
    master = SKU_MASTER_SCHEMA.validate(pd.read_parquet(processed_dir / "sku_master.parquet"))
    selection = {}
    for model in cfg.candidate_models:
        mcfg = replace(cfg, demand_model=model)
        selection[model] = validate(
            demand, master, cfg.selection_as_of, mcfg, seed + 1, until=cfg.validation_as_of
        )
    crit_opt = ("by criticality", "optimised")
    real_cost = {
        m: v["table"].set_index(["target", "strategy"]).loc[crit_opt, "real total_cost"]
        for m, v in selection.items()
    }
    cfg = replace(cfg, demand_model=min(real_cost, key=real_cost.get))
    oos = validate(demand, master, cfg.validation_as_of, cfg, seed + 3)
    val = {"selection": selection, "oos": oos}
    as_of = demand["period"].max()
    main = run_study(demand, master, as_of, cfg, seed, cfg.frontier_targets)
    front = frontier(main, cfg)
    sens = sensitivity(main, cfg)

    best = main["best"].merge(
        main["base"][["sku_id", "level", "fill", "total_cost"]].rename(
            columns={"level": "baseline_s", "fill": "baseline_fill", "total_cost": "baseline_cost"}
        ),
        on="sku_id",
    )
    m = main["master"].set_index("sku_id").loc[best["sku_id"]]
    best["order_up_to"] = np.where(
        best["policy"] == "RS", best["level"], best["level"] + m["moq"].to_numpy()
    )
    best["baseline_S"] = best["baseline_s"] + m["moq"].to_numpy()
    best.drop(columns=["kind"]).to_parquet(processed_dir / POLICY_FILE, index=False)
    main["costed"].to_parquet(processed_dir / GRID_FILE, index=False)
    front.to_parquet(processed_dir / FRONTIER_FILE, index=False)
    oos["table"].assign(demand_model=cfg.demand_model).to_parquet(
        processed_dir / OOS_FILE, index=False
    )
    reports_dir.mkdir(parents=True, exist_ok=True)
    out = reports_dir / "inventory_policy.md"
    out.write_text(report(main, front, sens, val, cfg), encoding="utf-8", newline="\n")
    o, b = totals(main["best"]), totals(main["base"])
    log.info(
        "%s model; policy cost %.0f vs baseline %.0f; fill %.3f vs %.3f; wrote %s",
        cfg.demand_model,
        o["total_cost"],
        b["total_cost"],
        o["fill"],
        b["fill"],
        out.name,
    )
    return out
