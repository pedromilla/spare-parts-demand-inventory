"""Light distribution helpers shared by the pipeline and the app (numpy and pandas only)."""

from __future__ import annotations

import numpy as np
import pandas as pd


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


def lognormal_params(mean: np.ndarray, cv: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(mu, sigma) of a lognormal with the given mean and coefficient of variation."""
    sigma2 = np.log1p(np.asarray(cv, dtype=float) ** 2)
    return np.log(np.asarray(mean, dtype=float)) - sigma2 / 2, np.sqrt(sigma2)
