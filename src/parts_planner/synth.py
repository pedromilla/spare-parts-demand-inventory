"""Calibrated synthetic spare-parts data: SKU master and intermittent monthly demand.

Demand = occurrence (Bernoulli) x size (1 + negative binomial). Per-SKU occurrence rate and
mean size are bootstrapped from the measured Car Parts SKUs (with jitter); the size variance
follows a variance-mean law fitted across all SKUs ("pooled"), because re-using each SKU's
own noisy CV² ("per_sku") adds sampling noise twice (see reports/synthetic_validation.md).
Seasonality, obsolescence, new SKUs and campaign spikes change *when* demand happens; the
occurrence profile is normalised so each SKU keeps its sampled rate over its active months.

The SKU master (cost, criticality, lead time, MOQ) has no public source: its distributions
are documented assumptions, to be stress-tested with sensitivity analysis (Step 3.5).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED, REPORTS, SEED
from parts_planner.intermittency import series_stats
from parts_planner.schemas import DEMAND_SCHEMA, SKU_MASTER_SCHEMA

log = logging.getLogger(__name__)

SYNTH_DEMAND_FILE = "synthetic_demand.parquet"
SYNTH_PROFILES_FILE = "synthetic_profiles.parquet"
SKU_MASTER_FILE = "sku_master.parquet"
MAX_REDRAWS = 50


@dataclass(frozen=True)
class SynthConfig:
    """Generator settings. Phenomena shares are assumptions, not measurements."""

    n_skus: int = 2674
    start: str = "1998-01"
    n_months: int = 51
    jitter_sd: float = 0.15  # log-scale noise on bootstrapped parameters
    p_max: float = 0.95
    share_seasonal: float = 0.30
    seasonal_amplitude: tuple[float, float] = (0.2, 0.6)
    share_obsolete: float = 0.25
    obsolete_start: tuple[float, float] = (0.3, 0.8)  # fraction of the horizon
    obsolete_decay_months: float = 6.0
    share_new: float = 0.08
    new_life_months: tuple[int, int] = (13, 30)
    n_campaigns: int = 3
    share_campaign: float = 0.20
    campaign_occurrence_mult: float = 2.0
    campaign_size_mult: tuple[float, float] = (1.5, 3.0)
    size_dispersion: str = "pooled"  # "pooled" variance-mean law or "per_sku" measured CV²
    id_prefix: str = "S"

    def without_phenomena(self) -> SynthConfig:
        """Same generator with seasonality, obsolescence, new SKUs and campaigns off."""
        return replace(self, share_seasonal=0.0, share_obsolete=0.0, share_new=0.0, n_campaigns=0)


@dataclass(frozen=True)
class MasterConfig:
    """Assumed SKU-master distributions (no public data on costs or lead times)."""

    cost_median: float = 40.0  # currency units per unit
    cost_log_sd: float = 1.0
    cost_demand_corr: float = -0.3  # slow movers tend to cost more
    criticality_probs: tuple[float, float, float] = (0.15, 0.35, 0.50)  # A, B, C
    lead_time_median_d: float = 21.0
    lead_time_log_sd: float = 0.6
    lead_time_bounds_d: tuple[float, float] = (2.0, 180.0)
    lead_time_cv_bounds: tuple[float, float] = (0.1, 0.6)


@dataclass(frozen=True)
class Calibration:
    """Measured parameters: per-SKU table plus the pooled size variance-mean law."""

    skus: pd.DataFrame  # p_occ, mean_size, cv2 (NaN CV² imputed with the median)
    var_coef: float  # Var(size) = var_coef * (mean_size - 1) ** var_exp
    var_exp: float


def fit_variance_law(stats: pd.DataFrame, n_bins: int = 10) -> tuple[float, float]:
    """Fit Var(size) = a * mu^b, mu = mean size - 1, on bin means of the sample variances.

    Bins are quantiles of mu among SKUs with >= 2 demands and mu > 0. Averaging the
    unbiased sample variances within a bin removes most of their sampling noise.
    """
    ok = (stats["n_demands"] >= 2) & (stats["mean_size"] > 1)
    mu = stats.loc[ok, "mean_size"] - 1
    var = stats.loc[ok, "cv2"] * stats.loc[ok, "mean_size"] ** 2
    bins = pd.qcut(mu, n_bins, duplicates="drop")
    means = pd.DataFrame({"mu": mu, "var": var}).groupby(bins, observed=True).mean()
    b, log_a = np.polyfit(np.log(means["mu"]), np.log(means["var"]), 1)
    return float(np.exp(log_a)), float(b)


def calibrate(demand: pd.DataFrame) -> Calibration:
    """Measure occurrence rate, mean size and size dispersion on a demand table."""
    stats = series_stats(demand)
    skus = pd.DataFrame(
        {
            "p_occ": stats["n_demands"] / stats["n_periods"],
            "mean_size": stats["mean_size"],
            "cv2": stats["cv2"].fillna(stats["cv2"].median()),
        }
    ).dropna()
    var_coef, var_exp = fit_variance_law(stats)
    return Calibration(skus.reset_index(drop=True), var_coef, var_exp)


def sample_sizes(
    mean_size: np.ndarray, cv2: np.ndarray, n_months: int, rng: np.random.Generator
) -> np.ndarray:
    """Draw (n_skus, n_months) demand sizes = 1 + X with E = mean_size and CV² = cv2.

    X is negative binomial when overdispersed, Poisson at equidispersion and binomial when
    the target variance is below the mean (common for parts sold one or two at a time).
    """
    mu = np.maximum(mean_size - 1.0, 0.0)
    var = cv2 * mean_size**2
    x = np.zeros((len(mu), n_months))
    pos = mu > 1e-9
    nb, under = pos & (var > mu * 1.0001), pos & (var < mu * 0.9999)
    pois = pos & ~nb & ~under
    if nb.any():
        p = mu[nb] / var[nb]
        r = mu[nb] ** 2 / (var[nb] - mu[nb])
        x[nb] = rng.negative_binomial(r[:, None], p[:, None], size=(nb.sum(), n_months))
    if under.any():
        trials = np.maximum(1, np.round(mu[under] / (1 - var[under] / mu[under])))
        prob = np.clip(mu[under] / trials, 0.0, 1.0)
        x[under] = rng.binomial(trials[:, None].astype(int), prob[:, None], (under.sum(), n_months))
    if pois.any():
        x[pois] = rng.poisson(mu[pois][:, None], size=(pois.sum(), n_months))
    return 1.0 + x


def _occurrence_weights(
    cfg: SynthConfig, n: int, rng: np.random.Generator
) -> tuple[np.ndarray, pd.DataFrame, np.ndarray]:
    """Relative occurrence weights per SKU-month, phenomenon flags and campaign months."""
    t = np.arange(cfg.n_months)
    w = np.ones((n, cfg.n_months))
    new = rng.random(n) < cfg.share_new
    seasonal = rng.random(n) < cfg.share_seasonal
    obsolete = (rng.random(n) < cfg.share_obsolete) & ~new
    campaign = rng.random(n) < cfg.share_campaign if cfg.n_campaigns else np.zeros(n, bool)
    amp = rng.uniform(*cfg.seasonal_amplitude, n)
    phase = rng.uniform(0, 12, n)
    w[seasonal] *= 1 + amp[seasonal, None] * np.sin(2 * np.pi * (t + phase[seasonal, None]) / 12)
    t0 = np.floor(rng.uniform(*cfg.obsolete_start, n) * cfg.n_months)
    decay = np.exp(-np.maximum(t - t0[:, None], 0) / cfg.obsolete_decay_months)
    w[obsolete] *= decay[obsolete]
    months = np.sort(rng.choice(cfg.n_months, cfg.n_campaigns, replace=False))
    w[np.ix_(campaign, months)] *= cfg.campaign_occurrence_mult
    life = rng.integers(cfg.new_life_months[0], cfg.new_life_months[1] + 1, n)
    launch = np.where(new, cfg.n_months - life, 0)
    flags = pd.DataFrame(
        {
            "launch_month": launch,
            "seasonal": seasonal,
            "obsolete": obsolete,
            "new": new,
            "campaign": campaign,
        }
    )
    return w, flags, months


def generate(
    calibration: Calibration, cfg: SynthConfig, rng: np.random.Generator
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Generate (long demand table, per-SKU profiles) from calibrated parameters."""
    if cfg.size_dispersion not in {"pooled", "per_sku"}:
        raise ValueError(f"unknown size_dispersion {cfg.size_dispersion!r}")
    n, n_months = cfg.n_skus, cfg.n_months
    table = calibration.skus
    pick = table.iloc[rng.integers(0, len(table), n)].reset_index(drop=True)
    jitter = rng.lognormal(0.0, cfg.jitter_sd, size=(3, n))
    p_occ = np.clip(pick["p_occ"].to_numpy() * jitter[0], 0.5 / n_months, cfg.p_max)
    mean_size = 1.0 + (pick["mean_size"].to_numpy() - 1.0) * jitter[1]
    if cfg.size_dispersion == "pooled":
        mu = mean_size - 1.0
        cv2 = calibration.var_coef * np.maximum(mu, 0.0) ** calibration.var_exp / mean_size**2
    else:
        cv2 = pick["cv2"].to_numpy() * jitter[2]

    w, flags, campaign_months = _occurrence_weights(cfg, n, rng)
    active = np.arange(n_months)[None, :] >= flags["launch_month"].to_numpy()[:, None]
    w_mean = np.where(active, w, 0).sum(1) / active.sum(1)
    prob = np.where(active, np.clip(p_occ[:, None] * w / w_mean[:, None], 0, cfg.p_max), 0)
    boost = np.ones((n, n_months))
    in_campaign = flags["campaign"].to_numpy()
    boost[np.ix_(in_campaign, campaign_months)] = rng.uniform(
        *cfg.campaign_size_mult, size=(in_campaign.sum(), len(campaign_months))
    )

    y = np.zeros((n, n_months))
    todo = np.ones(n, dtype=bool)
    for _ in range(MAX_REDRAWS):  # real series all have demand: condition on >= 1 demand
        occurs = rng.random((todo.sum(), n_months)) < prob[todo]
        sizes = sample_sizes(mean_size[todo], cv2[todo], n_months, rng)
        y[todo] = occurs * np.ceil(sizes * boost[todo])
        todo = (y * active).sum(1) == 0
        if not todo.any():
            break
    keep = ~todo  # SKUs still without demand after MAX_REDRAWS are dropped

    ids = np.array([f"{cfg.id_prefix}{i + 1:04d}" for i in range(n)])
    periods = pd.period_range(cfg.start, periods=n_months, freq="M").strftime("%Y-%m")
    rows, cols = np.nonzero(active & keep[:, None])
    demand = pd.DataFrame(
        {"sku_id": ids[rows], "period": periods.to_numpy()[cols], "qty": y[rows, cols]}
    )
    demand = demand.astype({"sku_id": "str", "period": "str", "qty": "int64"})
    profiles = flags.assign(sku_id=ids, p_occ=p_occ, mean_size=mean_size, cv2=cv2).loc[
        keep, ["sku_id", "p_occ", "mean_size", "cv2", *flags.columns]
    ]
    return DEMAND_SCHEMA.validate(demand), profiles.reset_index(drop=True)


def lognormal_params(mean: np.ndarray, cv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(mu, sigma) of a lognormal with the given mean and coefficient of variation."""
    sigma2 = np.log1p(np.asarray(cv, dtype=float) ** 2)
    return np.log(np.asarray(mean, dtype=float)) - sigma2 / 2, np.sqrt(sigma2)


def make_sku_master(
    demand: pd.DataFrame, rng: np.random.Generator, cfg: MasterConfig | None = None
) -> pd.DataFrame:
    """Synthetic master data for every SKU of a demand table (assumed distributions)."""
    cfg = cfg or MasterConfig()
    stats = series_stats(demand)
    n = len(stats)
    rate = np.log(stats["mean_size"].fillna(0) * stats["n_demands"] / stats["n_periods"] + 1e-3)
    z = (rate - rate.mean()) / (float(rate.std(ddof=0)) or 1.0)
    rho = cfg.cost_demand_corr
    noise = rho * z.to_numpy() + np.sqrt(1 - rho**2) * rng.standard_normal(n)
    cost = np.maximum(np.round(cfg.cost_median * np.exp(cfg.cost_log_sd * noise), 2), 0.5)
    lead = rng.lognormal(np.log(cfg.lead_time_median_d), cfg.lead_time_log_sd, n)
    moq_cheap = rng.choice([1, 5, 10], size=n, p=[0.4, 0.4, 0.2])
    moq_mid = rng.choice([1, 2, 5], size=n, p=[0.6, 0.3, 0.1])
    master = pd.DataFrame(
        {
            "sku_id": stats["sku_id"].astype(str),
            "unit_cost": cost,
            "criticality": rng.choice(["A", "B", "C"], size=n, p=cfg.criticality_probs),
            "lead_time_mean_d": np.round(np.clip(lead, *cfg.lead_time_bounds_d), 1),
            "lead_time_cv": np.round(rng.uniform(*cfg.lead_time_cv_bounds, n), 2),
            "moq": np.where(cost < 10, moq_cheap, np.where(cost <= 100, moq_mid, 1)),
        }
    ).astype({"moq": "int64", "criticality": "str"})
    return SKU_MASTER_SCHEMA.validate(master)


def run(
    processed_dir: Path = PROCESSED,
    reports_dir: Path = REPORTS,
    cfg: SynthConfig | None = None,
    seed: int = SEED,
) -> Path:
    """Generate synthetic demand and SKU master, validate them and write the report."""
    from parts_planner.synth_validation import validation_report  # needs scipy (pipeline)

    cfg = cfg or SynthConfig()
    real = DEMAND_SCHEMA.validate(pd.read_parquet(processed_dir / "demand.parquet"))
    calibration = calibrate(real)
    rng_full, rng_base, rng_ablation, rng_master = (
        np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(4)
    )
    synthetic, profiles = generate(calibration, cfg, rng_full)
    comparisons = {
        "no phenomena": generate(calibration, cfg.without_phenomena(), rng_base)[0],
        "per-SKU CV² (ablation)": generate(
            calibration, replace(cfg, size_dispersion="per_sku"), rng_ablation
        )[0],
    }
    master = pd.concat(
        [make_sku_master(real, rng_master), make_sku_master(synthetic, rng_master)],
        ignore_index=True,
    )
    SKU_MASTER_SCHEMA.validate(master)
    synthetic.to_parquet(processed_dir / SYNTH_DEMAND_FILE, index=False)
    profiles.to_parquet(processed_dir / SYNTH_PROFILES_FILE, index=False)
    master.to_parquet(processed_dir / SKU_MASTER_FILE, index=False)
    reports_dir.mkdir(parents=True, exist_ok=True)
    out = reports_dir / "synthetic_validation.md"
    datasets = {"full": synthetic} | comparisons
    text = validation_report(real, datasets, cfg, seed, calibration)
    out.write_text(text, encoding="utf-8", newline="\n")
    log.info(
        "wrote %s skus, %s master rows, %s", synthetic["sku_id"].nunique(), len(master), out.name
    )
    return out
