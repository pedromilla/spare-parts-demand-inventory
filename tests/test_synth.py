"""Tests for the calibrated synthetic generator and the SKU master."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from parts_planner import distributions, synth
from parts_planner.intermittency import series_stats
from parts_planner.schemas import DEMAND_SCHEMA, SKU_MASTER_SCHEMA

SMALL = synth.SynthConfig(n_skus=300)


@pytest.fixture(scope="module")
def calibration(toy_demand) -> synth.Calibration:
    return synth.calibrate(toy_demand)


def test_calibration_measures_every_sku(toy_demand, calibration) -> None:
    """One row per SKU with finite parameters and a positive variance law."""
    assert len(calibration.skus) == toy_demand["sku_id"].nunique()
    assert np.isfinite(calibration.skus.to_numpy()).all()
    assert calibration.var_coef > 0 and calibration.var_exp > 0


def test_fit_variance_law_recovers_a_known_law() -> None:
    """Exact Var = 2 mu^1.5 data is recovered (bin means add a small Jensen bias)."""
    mean_size = np.linspace(1.1, 6.0, 200)
    var = 2.0 * (mean_size - 1) ** 1.5
    stats = pd.DataFrame({"n_demands": 10, "mean_size": mean_size, "cv2": var / mean_size**2})
    a, b = distributions.fit_variance_law(stats)
    assert a == pytest.approx(2.0, rel=0.05) and b == pytest.approx(1.5, rel=0.05)


@pytest.mark.parametrize(
    ("mean_size", "var"), [(3.0, 6.0), (1.5, 0.25), (2.0, 1.0), (1.0, 0.0)]
)  # negative binomial, binomial, Poisson, constant
def test_sample_sizes_match_target_moments(mean_size: float, var: float) -> None:
    """Sizes are >= 1 and match the target mean and variance."""
    rng = np.random.default_rng(1)
    cv2 = np.array([var / mean_size**2])
    sizes = distributions.sample_sizes(np.array([mean_size]), cv2, 200_000, rng)[0]
    assert sizes.min() >= 1
    assert sizes.mean() == pytest.approx(mean_size, rel=0.02)
    assert sizes.var() == pytest.approx(var, rel=0.05, abs=1e-9)


def test_generate_is_valid_and_reproducible(calibration) -> None:
    """Output passes the demand contract, has demand in every SKU and is seed-stable."""
    demand, profiles = synth.generate(calibration, SMALL, np.random.default_rng(5))
    again, _ = synth.generate(calibration, SMALL, np.random.default_rng(5))
    pd.testing.assert_frame_equal(demand, again)
    DEMAND_SCHEMA.validate(demand)
    assert demand.groupby("sku_id")["qty"].sum().min() >= 1
    assert len(profiles) == demand["sku_id"].nunique() == SMALL.n_skus
    assert (demand["period"].min(), demand["period"].max()) == ("1998-01", "2002-03")


def test_new_skus_start_at_launch(calibration) -> None:
    """New SKUs only have rows from their launch month on."""
    cfg = replace(SMALL, share_new=0.5)
    demand, profiles = synth.generate(calibration, cfg, np.random.default_rng(2))
    rows = demand.groupby("sku_id").size()
    expected = cfg.n_months - profiles.set_index("sku_id")["launch_month"]
    pd.testing.assert_series_equal(rows, expected.loc[rows.index], check_names=False)
    assert profiles["new"].mean() == pytest.approx(0.5, abs=0.1)
    assert (rows < cfg.n_months).sum() == profiles["new"].sum()


def test_without_phenomena_switches_everything_off(calibration) -> None:
    """The comparison generator has no flags and full-length series."""
    cfg = SMALL.without_phenomena()
    demand, profiles = synth.generate(calibration, cfg, np.random.default_rng(4))
    assert not profiles[["seasonal", "obsolete", "new", "campaign"]].any().any()
    assert (demand.groupby("sku_id").size() == cfg.n_months).all()


def test_obsolescence_reduces_late_demand(calibration) -> None:
    """With every SKU obsolete, occurrence falls from the first to the last year."""
    cfg = replace(SMALL.without_phenomena(), share_obsolete=1.0)
    demand, _ = synth.generate(calibration, cfg, np.random.default_rng(6))
    occ = (demand["qty"] > 0).groupby(demand["period"]).mean().to_numpy()
    assert occ[-12:].mean() < 0.5 * occ[:12].mean()


def test_pooled_dispersion_follows_the_law(calibration) -> None:
    """Pooled targets equal a * mu^b / mean²; per-SKU targets do not."""
    _, prof = synth.generate(calibration, SMALL, np.random.default_rng(8))
    law = calibration.var_coef * (prof["mean_size"] - 1) ** calibration.var_exp
    np.testing.assert_allclose(prof["cv2"], law / prof["mean_size"] ** 2)
    per_sku = replace(SMALL, size_dispersion="per_sku")
    _, prof2 = synth.generate(calibration, per_sku, np.random.default_rng(8))
    assert not np.allclose(prof2["cv2"], law / prof2["mean_size"] ** 2)


def test_unknown_size_dispersion_raises(calibration) -> None:
    with pytest.raises(ValueError, match="size_dispersion"):
        synth.generate(calibration, replace(SMALL, size_dispersion="x"), np.random.default_rng())


def test_lognormal_params_reproduce_mean_and_cv() -> None:
    """Lead-time parameters: samples have the requested mean and CV."""
    mu, sigma = distributions.lognormal_params(np.array(30.0), np.array(0.4))
    x = np.random.default_rng(0).lognormal(mu, sigma, 400_000)
    assert x.mean() == pytest.approx(30.0, rel=0.01)
    assert x.std() / x.mean() == pytest.approx(0.4, rel=0.02)


def test_sku_master_contract_and_cost_relation(toy_demand) -> None:
    """One valid row per SKU; slow movers cost more on average (assumed rho < 0)."""
    master = synth.make_sku_master(toy_demand, np.random.default_rng(0))
    SKU_MASTER_SCHEMA.validate(master)
    assert sorted(master["sku_id"]) == sorted(toy_demand["sku_id"].unique())
    stats = series_stats(toy_demand).set_index("sku_id")
    rate = (stats["mean_size"] * stats["n_demands"] / stats["n_periods"]).loc[master["sku_id"]]
    rho = np.corrcoef(np.log(rate), np.log(master["unit_cost"]))[0, 1]
    assert rho < 0
    cheap = master["unit_cost"] < 10
    assert set(master.loc[~cheap & (master["unit_cost"] > 100), "moq"]) <= {1}


def test_run_writes_outputs_and_report(tmp_path, toy_demand) -> None:
    """run() writes synthetic demand, profiles, master and the validation report."""
    processed, reports = tmp_path / "processed", tmp_path / "reports"
    processed.mkdir()
    toy_demand.to_parquet(processed / "demand.parquet", index=False)
    out = synth.run(processed_dir=processed, reports_dir=reports, cfg=SMALL, seed=1)
    master = pd.read_parquet(processed / synth.SKU_MASTER_FILE)
    SKU_MASTER_SCHEMA.validate(master)
    assert len(master) == toy_demand["sku_id"].nunique() + SMALL.n_skus
    DEMAND_SCHEMA.validate(pd.read_parquet(processed / synth.SYNTH_DEMAND_FILE))
    text = out.read_text(encoding="utf-8")
    assert "## Verdict" in text and "per-SKU CV² (ablation)" in text
