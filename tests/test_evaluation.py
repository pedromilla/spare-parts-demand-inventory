"""Tests for backtest evaluation: scales, conformal intervals, metrics and selection."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from parts_planner import evaluation as ev

TAUS = ev.QUANTILES


def _demand(values: dict[str, list[int]]) -> pd.DataFrame:
    frames = []
    for sku, qty in values.items():
        periods = pd.period_range("2000-01", periods=len(qty), freq="M").strftime("%Y-%m")
        frames.append(pd.DataFrame({"sku_id": sku, "period": periods, "qty": qty}))
    return pd.concat(frames, ignore_index=True).astype({"qty": "int64", "sku_id": "str"})


def _rows(cutoffs: list[str], n_skus: int, rng: np.random.Generator) -> pd.DataFrame:
    """Forecast rows (one method, h=1) with random actuals and a constant forecast of 1."""
    out = []
    for c in cutoffs:
        nxt = (pd.Period(c, "M") + 1).strftime("%Y-%m")
        out.append(
            pd.DataFrame(
                {
                    "sku_id": [f"T{i}" for i in range(n_skus)],
                    "cutoff": c,
                    "period": nxt,
                    "h": 1,
                    "y": rng.poisson(1.0, n_skus).astype(float),
                    "method": "M",
                    "yhat": 1.0,
                    "scale": 1.0,
                    "scale_eff": 1.0,
                    "group": "intermittent",
                }
            )
        )
    return pd.concat(out, ignore_index=True)


def test_scale_uses_months_up_to_cutoff_only() -> None:
    """Mean absolute monthly change of the training months."""
    demand = _demand({"A": [0, 2, 0, 4, 9], "B": [1, 1, 1, 1, 1]})
    s = ev.scales(demand, ["2000-03", "2000-05"]).set_index(["sku_id", "cutoff"])["scale"]
    assert s[("A", "2000-03")] == pytest.approx(2.0)
    assert s[("A", "2000-05")] == pytest.approx((2 + 2 + 4 + 5) / 4)
    assert s[("B", "2000-05")] == 0.0


def test_intervals_use_only_residuals_known_at_the_cutoff() -> None:
    """Changing actuals after a cutoff does not change that cutoff's intervals."""
    cutoffs = [f"2000-{m:02d}" for m in range(1, 9)]
    df = _rows(cutoffs, 40, np.random.default_rng(0))
    a = ev.add_intervals(df, min_calibration=30)
    changed = df.copy()
    changed.loc[changed["period"] > "2000-05", "y"] = 99.0
    b = ev.add_intervals(changed, min_calibration=30)
    at = a["cutoff"] <= "2000-05"
    cols = [ev.qcol(t) for t in TAUS]
    pd.testing.assert_frame_equal(a.loc[at, cols], b.loc[at, cols])
    assert a.loc[a["cutoff"] == "2000-01", cols].isna().all().all()  # empty pool
    assert not a.loc[a["cutoff"] == "2000-08", cols].isna().any().any()


def test_interval_values_are_residual_quantiles_clipped_at_zero() -> None:
    """q_tau = yhat + scale * quantile of earlier scaled residuals, clipped at 0."""
    df = _rows(["2000-01", "2000-02"], 50, np.random.default_rng(1))
    out = ev.add_intervals(df, min_calibration=30)
    r = df.loc[df["cutoff"] == "2000-01", "y"] - 1.0  # period 2000-02 <= cutoff 2000-02
    row = out[out["cutoff"] == "2000-02"].iloc[0]
    for tau in TAUS:
        assert row[ev.qcol(tau)] == pytest.approx(max(0.0, 1.0 + np.quantile(r, tau)))


def test_too_small_pool_gives_no_interval() -> None:
    df = _rows(["2000-01", "2000-02"], 10, np.random.default_rng(2))
    out = ev.add_intervals(df, min_calibration=30)
    assert out[ev.qcol(TAUS[0])].isna().all()


def test_pinball_loss() -> None:
    assert ev.pinball(np.array([3.0]), np.array([1.0]), 0.9)[0] == pytest.approx(1.8)
    assert ev.pinball(np.array([1.0]), np.array([3.0]), 0.9)[0] == pytest.approx(0.2)


def test_score_scaled_metrics_and_coverage() -> None:
    """Scaled errors, sign of bias and coverage; zero scale is excluded."""
    base = {ev.qcol(t): v for t, v in zip(TAUS, [0, 1, 2, 4, 5, 6], strict=True)}
    df = pd.DataFrame(
        [
            {"y": 4.0, "yhat": 2.0, "scale": 2.0, **base},
            {"y": 4.0, "yhat": 2.0, "scale": 0.0, **base},
        ]
    )
    out = ev.score(df)
    assert out.loc[0, "ae_s"] == pytest.approx(1.0)
    assert out.loc[0, "err_s"] == pytest.approx(-1.0)  # under-forecast
    assert (out.loc[0, "cov50"], out.loc[0, "cov80"], out.loc[0, "cov95"]) == (1.0, 1.0, 1.0)
    assert out.loc[1, ["ae_s", "pinball_s", "cov80"]].isna().all()


def test_window_roles() -> None:
    cutoffs = [f"2000-{m:02d}" for m in range(1, 13)] + ["2001-01", "2001-02"]
    roles = ev.window_roles(cutoffs, n_calibration=6, n_selection=6)
    assert list(roles.values()).count("evaluation") == 2
    assert roles["2000-01"] == "calibration" and roles["2001-02"] == "evaluation"
    with pytest.raises(ValueError, match="more cutoffs"):
        ev.window_roles(cutoffs[:12])


def _scored(pinball: dict[tuple[str, str], float], mase: float = 1.0) -> pd.DataFrame:
    rows = [
        {"sku_id": f"T{i}", "cutoff": "2000-01", "h": 1, "group": g, "method": m, "ae_s": mase,
         "err_s": 0.0, "pinball_s": v, "cov50": 1.0, "cov80": 1.0, "cov95": 1.0}
        for (g, m), v in pinball.items()
        for i in range(5)
    ]  # fmt: skip
    return pd.DataFrame(rows)


def test_select_per_group_with_baseline_fallback() -> None:
    """Lowest pinball per group; ties broken by MASE; empty groups get the baseline."""
    scored = _scored({("lumpy", "TSB"): 0.2, ("lumpy", ev.BASELINE): 0.3})
    tie = _scored({("intermittent", "ADIDA"): 0.5}, mase=0.9)
    tie2 = _scored({("intermittent", "IMAPA"): 0.5}, mase=1.1)
    chosen = ev.select(pd.concat([scored, tie, tie2], ignore_index=True))
    assert chosen.to_dict() == {"intermittent": "ADIDA", "lumpy": "TSB", "inactive": ev.BASELINE}


def test_paired_bootstrap_detects_a_clear_gain() -> None:
    """Selection always better -> CI below 0; identical -> zero difference."""
    better = _scored({("lumpy", "TSB"): 0.2, ("lumpy", ev.BASELINE): 0.3})
    sel = pd.Series({"lumpy": "TSB"})
    boot = ev.paired_bootstrap(better, sel, n_boot=200).loc["all"]
    assert boot["mean_diff"] == pytest.approx(-0.1) and boot["ci_high"] < 0
    same = ev.paired_bootstrap(better, pd.Series({"lumpy": ev.BASELINE}), n_boot=200)
    assert same.loc["all", "mean_diff"] == 0.0


def test_prepare_scale_fallbacks() -> None:
    """Zero scale -> median positive scale of the group, else of all SKUs at the cutoff."""
    zeros = [0] * 15
    demand = _demand(
        {
            "A": [0, 2, 0, 4, 0, 1, 0, 2, 0, 1, 0, 3, 0, 2, 1],
            "B": zeros,  # inactive, scale 0
            "D": [3, *zeros[1:]],  # inactive; 13 changes up to the cutoff, scale 3/13
            "E": [*zeros[:-1], 1],  # no demand up to the cutoff
        }
    )
    master = pd.DataFrame({"sku_id": list("ABDE"), "unit_cost": 1.0})
    fc = pd.DataFrame(
        {"sku_id": list("ABDE"), "cutoff": "2001-02", "period": "2001-03", "h": 1,
         "y": 1.0, "method": "M", "yhat": 1.0}
    )  # fmt: skip
    out = ev.prepare(fc, demand, master).set_index("sku_id")
    assert out.loc[["B", "D"], "group"].tolist() == ["inactive", "inactive"]
    assert out.loc["B", "scale"] == 0.0
    assert out.loc["B", "scale_eff"] == pytest.approx(3 / 13)
    ab = demand[demand["sku_id"].isin(["A", "B"])]
    only = ev.prepare(fc[fc["sku_id"].isin(["A", "B"])], ab, master).set_index("sku_id")
    assert only.loc["B", "scale_eff"] == pytest.approx(only.loc["A", "scale"])


def test_small_group_uses_the_pool_of_all_groups() -> None:
    """A group below min_calibration gets intervals from all groups of that method and h."""
    df = _rows(["2000-01", "2000-02"], 40, np.random.default_rng(3))
    df.loc[df.index[:5], "group"] = "lumpy"
    df.loc[(df["cutoff"] == "2000-02") & (df["sku_id"] == "T0"), "group"] = "lumpy"
    out = ev.add_intervals(df, min_calibration=30)
    row = out[(out["cutoff"] == "2000-02") & (out["sku_id"] == "T0")].iloc[0]
    r_all = df.loc[df["cutoff"] == "2000-01", "y"] - 1.0
    assert row[ev.qcol(0.9)] == pytest.approx(max(0.0, 1.0 + np.quantile(r_all, 0.9)))
