"""Inventory policy search: demand draws, baseline, costs, selection and the full run."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from parts_planner import inventory as inv
from parts_planner import synth


def _master(lt: float, cv: float, n: int = 1) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "sku_id": [f"X{i}" for i in range(n)],
            "lead_time_mean_d": lt,
            "lead_time_cv": cv,
            "moq": 1,
        }
    )


def test_bootstrap_draws_stay_inside_history() -> None:
    hist = np.array([[0, 3, 0, 5], [0, 0, 0, 0]], dtype=float)
    demand, day, lead = inv.draws(
        hist, np.array([20.0, 20.0]), np.array([0.5, 0.5]), 30, 12, np.random.default_rng(0)
    )
    assert demand.shape == day.shape == lead.shape == (2, 30, 12)
    assert set(np.unique(demand[0])) == {0.0, 3.0, 5.0}
    assert not demand[1].any()
    assert lead.min() >= 1.0 and lead.max() <= 60.0 and day.max() < 30.0


def test_parametric_draws_match_rate_and_mean_and_have_a_tail() -> None:
    hist = np.tile([0.0, 2.0, 0.0, 4.0], 6)[None, :]  # rate 0.5, mean size 3, max 4
    demand, _, _ = inv.draws(
        hist,
        np.array([20.0]),
        np.array([0.3]),
        400,
        24,
        np.random.default_rng(1),
        model="parametric",
        size_law=(1.8, 1.5),
    )
    events = demand[demand > 0]
    assert (demand > 0).mean() == pytest.approx(0.5, abs=0.02)
    assert events.mean() == pytest.approx(3.0, abs=0.1)
    assert events.max() > hist.max()


def test_draws_reject_bad_model_settings() -> None:
    args = (np.ones((1, 4)), np.array([10.0]), np.array([0.2]), 2, 3, np.random.default_rng(0))
    with pytest.raises(ValueError, match="size_law"):
        inv.draws(*args, model="parametric")
    with pytest.raises(ValueError, match="unknown"):
        inv.draws(*args, model="poisson")


def test_normal_reorder_point_by_hand() -> None:
    """History 2,0,2,0: mean 1/month, variance 4/3; lead time 60 days (2 months).

    mu_LT = 2. sigma^2 = LT * var_d + mean_d^2 * sd_LT^2 = 60 * (4/3)/30 + (1/30)^2 * sd^2.
    CV 0: sigma = 1.633, z(0.95) = 1.645 -> ROP 4.69 -> order when IP <= 4.
    CV 0.5 (sd 30 days): sigma = 1.915 -> ROP 5.15 -> order when IP <= 5.
    """
    hist = np.array([[2.0, 0.0, 2.0, 0.0], [0.0, 0.0, 0.0, 0.0]])
    target = np.array([0.95, 0.95])
    assert inv.normal_reorder_point(hist, _master(60.0, 0.0, 2), target).tolist() == [4, -1]
    assert inv.normal_reorder_point(hist, _master(60.0, 0.5, 2), target).tolist() == [5, -1]


def test_costs_are_linear_and_by_criticality() -> None:
    cfg = inv.InventoryConfig()
    master = pd.DataFrame({"sku_id": ["X"], "unit_cost": [10.0], "criticality": ["A"]})
    stats = pd.DataFrame({"sku_id": ["X"], "on_hand_avg": [2.0], "lost_yr": [1.0]})
    row = inv.add_costs(stats, master, cfg).iloc[0]
    # holding 0.25 * 10 * 2 = 5; stockout 3 * 10 * 1 = 30
    assert (row.holding_cost, row.stockout_cost, row.total_cost) == (5.0, 30.0, 35.0)
    assert row.inventory_value == 20.0
    assert inv.add_costs(stats, master, cfg, 2.0, 0.5).iloc[0].total_cost == 25.0


def test_choose_cheapest_meeting_target_else_highest_fill() -> None:
    costed = pd.DataFrame(
        {
            "sku_id": ["X", "X", "X", "Y", "Y"],
            "fill": [0.90, 0.96, 0.99, 0.5, 0.8],
            "total_cost": [5.0, 8.0, 7.0, 1.0, 3.0],
            "on_hand_avg": [1.0, 2.0, 3.0, 0.0, 1.0],
        }
    )
    best = inv.choose(costed, pd.Series({"X": 0.95, "Y": 0.95}))
    assert best["sku_id"].tolist() == ["X", "Y"]
    assert best["total_cost"].tolist() == [7.0, 3.0]
    assert best["met"].tolist() == [True, False]


def test_totals_use_aggregate_fill() -> None:
    rows = pd.DataFrame(
        {
            "demand_yr": [10.0, 30.0],
            "lost_yr": [1.0, 3.0],
            "fill": [0.9, 0.9],
            "target": [0.95, 0.9],
            "total_cost": [1.0, 2.0],
            "holding_cost": [1.0, 1.0],
            "stockout_cost": [0.0, 1.0],
            "inventory_value": [4.0, 4.0],
        }
    )
    out = inv.totals(rows)
    assert out["fill"] == pytest.approx(0.9) and out["target_met"] == 0.5
    assert out["total_cost"] == 3.0


def test_grid_levels_start_at_zero_and_increase() -> None:
    hist = np.array([[0, 1, 0, 2], [0, 0, 0, 0], [10, 20, 0, 30]], dtype=float)
    master = _master(30.0, 0.3, 3).assign(moq=[1, 5, 1])
    levels = inv.grid_levels(hist, master, 6)
    assert levels.shape == (3, 6) and (levels[:, 0] == 0).all()
    assert (np.diff(levels, axis=1) >= 1).all()
    assert levels[2, -1] > levels[0, -1]


@pytest.fixture(scope="module")
def small_run(tmp_path_factory, toy_demand):
    """Full run on 60 toy SKUs with a tiny simulation budget."""
    out = tmp_path_factory.mktemp("inventory")
    demand = toy_demand[toy_demand["sku_id"].isin([f"T{i}" for i in range(1, 61)])]
    master = synth.make_sku_master(demand, np.random.default_rng(0))
    demand.to_parquet(out / "demand.parquet", index=False)
    master.to_parquet(out / "sku_master.parquet", index=False)
    cfg = replace(
        inv.InventoryConfig(),
        reps=4,
        months=6,
        warmup=1,
        grid_size=5,
        frontier_targets=(0.9, 0.95),
        chunk_skus=25,
    )
    report = inv.run(processed_dir=out, reports_dir=out / "reports", cfg=cfg, seed=3)
    return out, report, cfg


def test_run_writes_policy_frontier_and_report(small_run) -> None:
    out, report, cfg = small_run
    policy = pd.read_parquet(out / inv.POLICY_FILE)
    assert len(policy) == 60 and policy["sku_id"].is_unique
    assert set(policy["policy"]) <= {"RS", "sS"}
    s_s = policy["policy"] == "sS"
    assert (policy.loc[s_s, "order_up_to"] > policy.loc[s_s, "level"]).all()
    front = pd.read_parquet(out / inv.FRONTIER_FILE)
    assert set(front["strategy"]) == {"optimised", "normal baseline"}
    assert sorted(front["target"].unique()) == list(cfg.frontier_targets)
    text = report.read_text(encoding="utf-8")
    for heading in (
        "## Recommended policies",
        "## Simulated efficient frontier",
        "## Out-of-sample",
    ):
        assert heading in text
    assert "nan" not in text.lower()


def test_run_is_deterministic(small_run, tmp_path) -> None:
    out, report, cfg = small_run
    for name in ("demand.parquet", "sku_master.parquet"):
        (tmp_path / name).write_bytes((out / name).read_bytes())
    again = inv.run(processed_dir=tmp_path, reports_dir=tmp_path / "reports", cfg=cfg, seed=3)
    assert again.read_text(encoding="utf-8") == report.read_text(encoding="utf-8")


def test_matched_fill_interpolates_or_reports_unreachable() -> None:
    def table(opt_fill: float) -> pd.DataFrame:
        return pd.DataFrame(
            {
                "target": ["by criticality", "by criticality", "0.9", "0.99"],
                "strategy": ["optimised"] + ["normal baseline"] * 3,
                "real fill": [opt_fill, 0.7, 0.8, 0.9],
                "real total_cost": [90.0, 50.0, 100.0, 200.0],
            }
        )

    # baseline frontier (0.8, 100) -> (0.9, 200): at 0.85 it costs 150
    assert "about 150 (the optimised policy costs 40.0% less)" in inv.matched_fill(table(0.85))
    assert "does not reach" in inv.matched_fill(table(0.95))
