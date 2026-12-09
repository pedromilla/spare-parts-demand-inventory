"""Shared fixtures: a small, seeded, Car-Parts-like demand table (no downloads)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest


def make_toy_demand(n_skus: int = 240, n_months: int = 51, seed: int = 0) -> pd.DataFrame:
    """Intermittent monthly demand: Bernoulli occurrence x (1 + Poisson) sizes."""
    rng = np.random.default_rng(seed)
    p = rng.uniform(0.05, 0.6, n_skus)
    lam = rng.gamma(1.0, 1.0, n_skus)
    qty = (rng.random((n_skus, n_months)) < p[:, None]) * (
        1 + rng.poisson(lam[:, None], (n_skus, n_months))
    )
    qty[:, 0] = np.maximum(qty[:, 0], 1)  # every SKU has at least one demand
    periods = pd.period_range("1998-01", periods=n_months, freq="M").strftime("%Y-%m")
    return pd.DataFrame(
        {
            "sku_id": np.repeat([f"T{i + 1}" for i in range(n_skus)], n_months).astype(str),
            "period": np.tile(periods.to_numpy(), n_skus).astype(str),
            "qty": qty.ravel().astype("int64"),
        }
    )


@pytest.fixture(scope="session")
def toy_demand() -> pd.DataFrame:
    """Seeded toy demand shared by the synthetic-data tests."""
    return make_toy_demand()
