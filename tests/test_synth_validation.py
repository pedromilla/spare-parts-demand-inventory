"""Tests for the synthetic-data validation helpers."""

from __future__ import annotations

import pandas as pd
import pytest

from parts_planner import synth_validation as sv
from parts_planner.markdown import md_table
from tests.conftest import make_toy_demand


def test_identical_data_passes_everything(toy_demand) -> None:
    """Real vs itself: D = 0 for every statistic and rho = 1."""
    ks = sv.ks_table(toy_demand, toy_demand)
    assert ks["D"].max() == pytest.approx(0.0)
    assert ks["pass"].all()
    table, rho, (n_real, n_syn) = sv.ranking_consistency(toy_demand, toy_demand)
    assert rho == pytest.approx(1.0)
    assert n_real == n_syn > 0
    assert sorted(table["real_rank"]) == list(range(1, len(sv.METHODS) + 1))


def test_ks_detects_a_different_dataset(toy_demand) -> None:
    """Much sparser demand fails the ADI and zero-share criteria."""
    sparse = toy_demand.copy()
    sparse.loc[sparse.index % 3 != 0, "qty"] = 0
    sparse = pd.concat([sparse, make_toy_demand(n_skus=10, seed=9)], ignore_index=True)
    sparse = sparse.drop_duplicates(["sku_id", "period"])
    ks = sv.ks_table(toy_demand, sparse).set_index("statistic")
    assert not ks.loc["zero_share", "pass"]


def test_yearly_occurrence() -> None:
    """Share of SKU-months with demand, per calendar year."""
    demand = pd.DataFrame(
        {
            "sku_id": ["A"] * 4,
            "period": ["2001-11", "2001-12", "2002-01", "2002-02"],
            "qty": [1, 0, 0, 0],
        }
    )
    assert sv.yearly_occurrence(demand).to_dict() == {2001: 0.5, 2002: 0.0}


def test_md_table_keeps_integers_and_flags() -> None:
    """Integers stay integers; failing flags are bold."""
    df = pd.DataFrame({"rank": [1, 2], "D": [0.05, 0.2], "pass": [True, False]}, index=["a", "b"])
    text = md_table(df, "stat")
    assert "| a | 1 | 0.050 | yes |" in text
    assert "| b | 2 | 0.200 | **no** |" in text
