"""Tests for the Syntetos-Boylan x ABC classification, on series of known class."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from parts_planner import classify as cl
from parts_planner.distributions import sample_sizes

N_MONTHS = 600  # long series: sample ADI and CV² are close to their true values

# (probability of demand per month, mean size, CV² of sizes) -> expected class
KNOWN = {
    "smooth": (1.0, 3.0, 0.1),
    "erratic": (1.0, 3.0, 1.0),
    "intermittent": (0.3, 3.0, 0.1),
    "lumpy": (0.3, 3.0, 1.0),
}


def _long(qty: dict[str, np.ndarray], start: str = "1960-01") -> pd.DataFrame:
    """Long demand table from {sku_id: monthly quantities}."""
    frames = []
    for sku, values in qty.items():
        periods = pd.period_range(start, periods=len(values), freq="M").strftime("%Y-%m")
        frames.append(pd.DataFrame({"sku_id": sku, "period": periods, "qty": values}))
    return pd.concat(frames, ignore_index=True).astype({"qty": "int64", "sku_id": "str"})


def _master(ids, cost: float | dict[str, float] = 10.0) -> pd.DataFrame:
    costs = [cost[i] if isinstance(cost, dict) else cost for i in ids]
    return pd.DataFrame({"sku_id": list(ids), "unit_cost": costs})


@pytest.fixture(scope="module")
def known_series() -> pd.DataFrame:
    """One long series per Syntetos-Boylan class, from the synthetic size sampler."""
    rng = np.random.default_rng(11)
    qty = {}
    for name, (p, mean_size, cv2) in KNOWN.items():
        sizes = sample_sizes(np.array([mean_size]), np.array([cv2]), N_MONTHS, rng)[0]
        occurs = rng.random(N_MONTHS) < p
        occurs[-1] = True  # active until the end
        qty[name] = (occurs * sizes).astype(int)
    return _long(qty)


def test_known_classes_are_recovered(known_series) -> None:
    """Series generated in each quadrant are classified in that quadrant."""
    out = cl.classify(known_series, _master(KNOWN)).set_index("sku_id")
    assert out["demand_class"].to_dict() == {name: name for name in KNOWN}
    assert not out["inactive"].any()


@pytest.mark.parametrize(
    ("adi", "cv2", "expected"),
    [
        (1.31, 0.48, "smooth"),
        (1.31, 0.49, "erratic"),
        (1.32, 0.48, "intermittent"),
        (1.32, 0.49, "lumpy"),
    ],
)
def test_cut_offs_go_to_the_irregular_side(adi: float, cv2: float, expected: str) -> None:
    """Values exactly on a cut-off are classified on the more irregular side."""
    assert cl.sb_quadrant(np.array([adi]), np.array([cv2]))[0] == expected


def test_trailing_zeros_make_a_sku_inactive_not_smooth() -> None:
    """Monthly demand that stopped 20 months ago: ADI = 1 but the class is inactive."""
    qty = np.r_[np.full(30, 2), np.zeros(20, int)]
    out = cl.classify(_long({"X": qty}), _master(["X"])).iloc[0]
    assert out["adi"] == pytest.approx(1.0)
    assert out["sb_class"] == "smooth" and out["inactive"]
    assert out["demand_class"] == "inactive" and out["segment"] == "C-inactive"


def test_single_demand_is_insufficient() -> None:
    """CV² is undefined with one demand."""
    qty = np.r_[np.zeros(20, int), 3, np.zeros(5, int)]
    out = cl.classify(_long({"X": qty}), _master(["X"])).iloc[0]
    assert np.isnan(out["cv2"]) and out["demand_class"] == "insufficient"


def test_abc_by_cumulative_value_share() -> None:
    """A while the value ranked above is < 80 %, B while < 95 %, zero value is C."""
    value = np.array([5.0, 80.0, 0.0, 15.0, 0.0])
    assert cl.abc_classes(value).tolist() == ["C", "A", "C", "B", "C"]
    assert cl.abc_classes(np.array([1.0])).tolist() == ["A"]  # top SKU is always A
    assert cl.abc_classes(np.zeros(3)).tolist() == ["C", "C", "C"]


def test_annual_value_uses_last_months_and_unit_cost() -> None:
    """Annual value = 12 x mean monthly units in the last 12 months x unit cost."""
    qty = {"X": np.r_[np.full(12, 9), np.tile([1, 0], 6)], "Y": np.tile([0, 2], 12)}
    out = cl.classify(_long(qty), _master(qty, {"X": 10.0, "Y": 1.0})).set_index("sku_id")
    assert out.loc["X", "annual_qty"] == pytest.approx(6.0)
    assert out.loc["X", "annual_value"] == pytest.approx(60.0)
    assert out.loc["Y", "annual_value"] == pytest.approx(12.0)
    assert out["abc_class"].to_dict() == {"X": "A", "Y": "B"}


def test_as_of_ignores_later_months(known_series) -> None:
    """Changing months after the cut does not change the classification."""
    as_of = "1990-12"
    changed = known_series.copy()
    changed.loc[changed["period"] > as_of, "qty"] = 0
    master = _master(KNOWN)
    a, b = cl.classify(known_series, master, as_of), cl.classify(changed, master, as_of)
    pd.testing.assert_frame_equal(a, b)
    assert (a["as_of"] == as_of).all()
    with pytest.raises(ValueError, match="no demand"):
        cl.classify(known_series, master, "1900-01")


def test_missing_unit_cost_raises(known_series) -> None:
    with pytest.raises(ValueError, match="unit_cost"):
        cl.classify(known_series, _master(["smooth"]))


def test_crosstab_totals(known_series) -> None:
    """Counts add up to the SKUs; value shares add up to 1."""
    table = cl.crosstab(cl.classify(known_series, _master(KNOWN)))
    assert table["total"].sum() == len(KNOWN)
    assert table["value_share"].sum() == pytest.approx(1.0)


def test_run_writes_table_and_report(tmp_path, toy_demand) -> None:
    """run() classifies real and synthetic demand and writes both outputs."""
    from parts_planner import synth

    synth_demand = toy_demand.assign(sku_id="S" + toy_demand["sku_id"].str[1:])
    master = pd.concat(
        [
            synth.make_sku_master(toy_demand, np.random.default_rng(0)),
            synth.make_sku_master(synth_demand, np.random.default_rng(1)),
        ],
        ignore_index=True,
    )
    toy_demand.to_parquet(tmp_path / "demand.parquet", index=False)
    synth_demand.to_parquet(tmp_path / "synthetic_demand.parquet", index=False)
    master.to_parquet(tmp_path / "sku_master.parquet", index=False)
    out = cl.run(processed_dir=tmp_path, reports_dir=tmp_path / "reports")
    table = pd.read_parquet(tmp_path / cl.CLASSIFICATION_FILE)
    assert len(table) == 2 * toy_demand["sku_id"].nunique()
    assert set(table["dataset"]) == {"carparts", "synthetic"}
    text = out.read_text(encoding="utf-8")
    assert "## carparts" in text and "value share" in text
