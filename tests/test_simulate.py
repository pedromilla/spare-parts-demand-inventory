"""Hand-checked cases for the inventory simulator."""

from __future__ import annotations

import numpy as np
import pytest

from parts_planner.simulate import simulate, trace


def _one(values: list[float]) -> np.ndarray:
    return np.array([values], dtype=float)


def test_rs_by_hand() -> None:
    """(R,S)=(1 month, 2), demand 1 unit on day 10 of each month, lead time 5 days.

    Month 0: start with 2, no order; demand -> 1 on hand; holding 2*10 + 1*20 = 40.
    Month 1: review orders 1 (arrives day 35); 1*5 + 2*5 before the demand, 1*20 after = 35.
    """
    res = simulate(
        "RS",
        np.array([2]),
        np.array([1]),
        demand=_one([1, 1]),
        day=_one([10, 10]),
        lead_time=_one([5, 5]),
    )
    assert res.on_hand_days[0] == pytest.approx(75.0)
    assert (res.demand[0], res.lost[0], res.orders[0]) == (2, 0, 1)
    assert res.days == 60.0


def test_ss_orders_after_demand_and_respects_moq() -> None:
    """(s,S) with s=0, MOQ=3: S=3; a demand of 3 empties stock and triggers an order of 3.

    Month 0: 3 units for 10 days, demand 3 -> 0, order 3 arriving day 15 (10 + 5):
    holding 3*10 + 3*15 = 75. Month 1: demand 4 on day 0 -> 3 served, 1 lost, reorder.
    """
    res = simulate(
        "sS",
        np.array([0]),
        np.array([3]),
        demand=_one([3, 4]),
        day=_one([10, 0]),
        lead_time=_one([5, 40]),
    )
    assert res.on_hand_days[0] == pytest.approx(75.0)
    assert (res.demand[0], res.lost[0], res.orders[0]) == (7, 1, 2)


def test_no_stock_policies_lose_everything() -> None:
    """S=0 under (R,S) and s=-1 under (s,S) never hold stock."""
    for policy, level in (("RS", 0), ("sS", -1)):
        res = simulate(
            policy,
            np.array([level]),
            np.array([5]),
            demand=_one([2, 0, 1]),
            day=_one([1, 1, 1]),
            lead_time=_one([3, 3, 3]),
        )
        assert res.lost[0] == 3 and res.on_hand_days[0] == 0 and res.orders[0] == 0


def test_warmup_months_are_not_counted() -> None:
    res = simulate(
        "RS",
        np.array([1]),
        np.array([1]),
        demand=_one([5, 1]),  # month 0 loses 4 units, but it is warm-up
        day=_one([0, 5]),  # reorder placed on day 30 arrives on day 31, before day 35
        lead_time=_one([1, 1]),
        warmup=1,
    )
    assert (res.demand[0], res.lost[0], res.days) == (1, 0, 30.0)


@pytest.mark.parametrize("policy", ["RS", "sS"])
def test_more_stock_never_lowers_fill_or_holding(policy: str) -> None:
    """With common random numbers, raising the level raises fill and average stock."""
    rng = np.random.default_rng(0)
    n, months = 400, 36
    demand = (rng.random((n, months)) < 0.3) * rng.integers(1, 4, (n, months))
    day = rng.uniform(0, 30, (n, months))
    lead = rng.lognormal(np.log(25), 0.5, (n, months))
    fills, stock = [], []
    for level in range(0, 6):
        res = simulate(policy, np.full(n, level), np.ones(n), demand, day, lead, warmup=3)
        fills.append(res.served.sum() / res.demand.sum())
        stock.append(res.on_hand_days.sum())
    assert np.all(np.diff(fills) >= -1e-12) and np.all(np.diff(stock) >= 0)
    assert fills[-1] > 0.9


def test_unknown_policy_and_bad_warmup() -> None:
    args = (np.array([1]), np.array([1]), _one([1]), _one([1]), _one([1]))
    with pytest.raises(ValueError, match="policy"):
        simulate("Qr", *args)
    with pytest.raises(ValueError, match="warm-up"):
        simulate("RS", *args, warmup=1)


@pytest.mark.parametrize("policy", ["RS", "sS"])
def test_trace_matches_the_vectorised_simulator(policy: str) -> None:
    rng = np.random.default_rng(5)
    months = 30
    for _ in range(40):
        level = float(rng.integers(-1 if policy == "sS" else 0, 6))
        moq = float(rng.choice([1, 2, 5]))
        demand = (rng.random(months) < 0.4) * rng.integers(1, 5, months)
        day = rng.uniform(0, 30, months)
        lead = rng.lognormal(np.log(20), 0.6, months).clip(1, 90)
        res = simulate(
            policy, np.array([level]), np.array([moq]), demand[None], day[None], lead[None]
        )
        events = trace(policy, level, moq, demand, day, lead)
        lost = sum(e["lost"] for e in events)
        orders = sum(e["kind"] == "order" for e in events)
        times = np.array([e["time"] for e in events])
        stock = np.array([e["on_hand"] for e in events])
        area = float(np.sum(stock[:-1] * np.diff(times)))
        assert lost == pytest.approx(res.lost[0])
        assert orders == res.orders[0]
        assert area == pytest.approx(res.on_hand_days[0])
