"""Vectorised Monte Carlo of (R, S) and (s, S) inventory policies with stochastic lead time.

Time is in days; a month is 30 days and holds at most one demand event (the data are
monthly totals), at a random day. Unmet demand is lost (covered by an emergency supply
outside the stock, which carries the stockout cost). There is no fixed ordering cost, so the
lot size of (s, S) is the minimum order quantity (S = s + MOQ).

- (R, S): review every month start; order max(S - IP, MOQ) when IP < S.
- (s, S): continuous review; after a demand, order max(S - IP, MOQ) when IP <= s.

IP = on hand + on order. Every row k of the inputs is one independent run (SKU x replicate x
parameter); runs that share demand and lead-time draws use common random numbers.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MONTH_DAYS = 30.0
POLICIES = ("RS", "sS")


@dataclass(frozen=True)
class SimResult:
    """Totals per run over the evaluated months (after warm-up)."""

    on_hand_days: np.ndarray  # integral of on-hand units over days
    demand: np.ndarray
    lost: np.ndarray
    orders: np.ndarray
    days: float  # evaluated days per run

    @property
    def served(self) -> np.ndarray:
        return self.demand - self.lost


def _arrivals(
    on_hand: np.ndarray, qty: np.ndarray, arr: np.ndarray, start: np.ndarray, end: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Receive orders arriving in (start, end]: return new on-hand and on-hand-days."""
    due = arr <= end[:, None]
    early = np.where(due, qty * (end[:, None] - np.where(due, arr, 0.0)), 0.0)
    integral = on_hand * (end - start) + early.sum(axis=1)
    on_hand = on_hand + np.sum(qty * due, axis=1)
    qty[due] = 0.0
    arr[due] = np.inf
    return on_hand, integral


def simulate(
    policy: str,
    level: np.ndarray,
    moq: np.ndarray,
    demand: np.ndarray,
    day: np.ndarray,
    lead_time: np.ndarray,
    warmup: int = 0,
) -> SimResult:
    """Simulate K runs over T months.

    level: S for (R, S) or s for (s, S), shape (K,). moq: shape (K,).
    demand, day, lead_time: shape (K, T); demand size in each month, day of the demand in
    [0, 30) and lead time in days of an order placed that month (at most one per month).
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}")
    level = np.asarray(level, dtype=float)
    moq = np.maximum(np.asarray(moq, dtype=float), 1.0)
    n_runs, n_months = demand.shape
    if warmup >= n_months:
        raise ValueError("warm-up must be shorter than the horizon")
    order_up_to = level if policy == "RS" else level + moq
    slots = int(np.ceil(np.max(lead_time) / MONTH_DAYS)) + 2  # outstanding orders at once
    qty = np.zeros((n_runs, slots))
    arr = np.full((n_runs, slots), np.inf)
    on_hand = np.where(level >= 0, order_up_to, 0.0)  # s = -1: never stocks
    totals = {k: np.zeros(n_runs) for k in ("on_hand_days", "demand", "lost", "orders")}

    def place(when: np.ndarray, mask: np.ndarray, month: int) -> np.ndarray:
        position = on_hand + qty.sum(axis=1)
        need = order_up_to - position
        trigger = mask & ((need > 0) if policy == "RS" else (position <= level))
        slot = month % slots
        qty[trigger, slot] = np.maximum(need[trigger], moq[trigger])
        arr[trigger, slot] = when[trigger] + lead_time[trigger, month]
        return trigger

    everyone = np.ones(n_runs, dtype=bool)
    for t in range(n_months):
        start = np.full(n_runs, t * MONTH_DAYS)
        when = start + day[:, t]
        end = start + MONTH_DAYS
        placed = place(start, everyone, t) if policy == "RS" else np.zeros(n_runs, dtype=bool)
        on_hand, before = _arrivals(on_hand, qty, arr, start, when)
        d = demand[:, t].astype(float)
        served = np.minimum(on_hand, d)
        on_hand = on_hand - served
        if policy == "sS":
            placed = place(when, d > 0, t)
        on_hand, after = _arrivals(on_hand, qty, arr, when, end)
        if t >= warmup:
            totals["on_hand_days"] += before + after
            totals["demand"] += d
            totals["lost"] += d - served
            totals["orders"] += placed
    return SimResult(days=(n_months - warmup) * MONTH_DAYS, **totals)


def trace(
    policy: str,
    level: float,
    moq: float,
    demand: np.ndarray,
    day: np.ndarray,
    lead_time: np.ndarray,
) -> list[dict]:
    """Event log of one run, with the same rules as `simulate` (used to plot a trajectory).

    Each event has time (days), kind (start, arrival, demand, order), qty, lost, on_hand and
    position after the event. A "start" event opens the run and each month.
    """
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}")
    moq = max(float(moq), 1.0)
    order_up_to = level if policy == "RS" else level + moq
    on_hand = order_up_to if level >= 0 else 0.0
    pending: list[tuple[float, float]] = []  # (arrival time, qty)
    events: list[dict] = []

    def log(time: float, kind: str, qty: float = 0.0, lost: float = 0.0) -> None:
        position = on_hand + sum(q for _, q in pending)
        events.append(
            {
                "time": time,
                "kind": kind,
                "qty": qty,
                "lost": lost,
                "on_hand": on_hand,
                "position": position,
            }
        )

    def receive(until: float) -> None:
        nonlocal on_hand
        for when, qty in sorted(p for p in pending if p[0] <= until):
            pending.remove((when, qty))
            on_hand += qty
            log(when, "arrival", qty)

    def order(time: float, month: int) -> None:
        position = on_hand + sum(q for _, q in pending)
        need = order_up_to - position
        if (need > 0) if policy == "RS" else (position <= level):
            pending.append((time + float(lead_time[month]), max(need, moq)))
            log(time, "order", max(need, moq))

    for t in range(len(demand)):
        start = t * MONTH_DAYS
        log(start, "start")
        if policy == "RS":
            order(start, t)
        when = start + float(day[t])
        receive(when)
        d = float(demand[t])
        if d > 0:
            served = min(on_hand, d)
            on_hand -= served
            log(when, "demand", d, d - served)
            if policy == "sS":
                order(when, t)
        receive(start + MONTH_DAYS)
    log(len(demand) * MONTH_DAYS, "start")
    return events
