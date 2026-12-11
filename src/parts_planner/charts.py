"""The app's charts (V1–V4) with Spanish labels, shared by the app and `make figures`.

Light module: numpy, pandas and plotly only, so it also runs in the browser with stlite.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from parts_planner import planner
from parts_planner.fmt import num, pct
from parts_planner.intermittency import ADI_CUT, CV2_CUT
from parts_planner.viz import CHART, CONTEXT_GRAY, PALETTE, apply_theme

CLASS_LABEL = {
    "intermittent": "intermitente",
    "lumpy": "irregular",
    "smooth": "suave",
    "erratic": "errática",
    "inactive": "inactiva",
    "insufficient": "insuficiente",
}
CLASS_COLORS = {
    "intermittent": CHART[1],
    "lumpy": CHART[0],
    "smooth": CHART[2],
    "erratic": CHART[3],
}
STRATEGY_LABEL = {"optimised": "Optimizada", "normal baseline": "Baseline normal"}
STRATEGY_COLORS = {"optimised": PALETTE["accent"], "normal baseline": CONTEXT_GRAY}
SOURCE_LABEL = {"simulated": "simulación", "real demand": "demanda real"}
CV2_FLOOR = 0.01  # CV² = 0 (all demand sizes equal) is drawn at this value on the log axis
BANDS = (("q2.5", "q97.5", 95, 0.18), ("q10", "q90", 80, 0.30), ("q25", "q75", 50, 0.45))


def target_name(label: str) -> str:
    """'objetivos por criticidad' or '95 % para todas las piezas'."""
    if label == planner.CRITERIA_LABEL:
        return "objetivos por criticidad"
    return f"{pct(float(label), decimals=0)} para todas las piezas"


def target_short(label: str) -> str:
    """'por criticidad' or '95 %' (slider labels)."""
    return "por criticidad" if label == planner.CRITERIA_LABEL else pct(float(label), decimals=0)


def _finish(fig: go.Figure) -> go.Figure:
    """Palette, font and Spanish decimal and thousands separators."""
    fig.update_layout(separators=",.")
    return apply_theme(fig)


def default_sku(bundle: dict) -> str:
    """Part shown first: the largest yearly consumption (value if known, else units)."""
    skus = bundle["skus"]
    order = "annual_value" if "annual_value" in skus else "annual_qty"
    return str(skus.sort_values(order, ascending=False)["sku_id"].iloc[0])


# ---------------------------------------------------------------- V1


def classification_figure(skus: pd.DataFrame, webgl: bool = True) -> go.Figure:
    """ADI against CV² on log axes, one colour per Syntetos-Boylan class."""
    shown = skus[skus["demand_class"].isin(CLASS_COLORS)].copy()
    shown["cv2_plot"] = shown["cv2"].clip(lower=CV2_FLOOR)
    trace = go.Scattergl if webgl else go.Scatter
    fig = go.Figure()
    for cls, color in CLASS_COLORS.items():
        part = shown[shown["demand_class"] == cls]
        fig.add_trace(
            trace(
                x=part["adi"],
                y=part["cv2_plot"],
                mode="markers",
                name=f"{CLASS_LABEL[cls]} ({num(len(part))})",
                marker={"color": color, "size": 6, "opacity": 0.7},
                customdata=part["sku_id"],
                hovertemplate="%{customdata}<br>ADI %{x:.2f}<br>CV² %{y:.2f}<extra></extra>",
            )
        )
    fig.add_vline(x=ADI_CUT, line_dash="dash", line_color=PALETTE["text_muted"])
    fig.add_hline(y=CV2_CUT, line_dash="dash", line_color=PALETTE["text_muted"])
    corners = (
        (1.1, 5.0, "erratic"),
        (1.1, 0.025, "smooth"),
        (40.0, 5.0, "lumpy"),
        (40.0, 0.025, "intermittent"),
    )
    for x, y, cls in corners:
        _quadrant(fig, x, y, CLASS_LABEL[cls])
    adi, cv2 = num(ADI_CUT, decimals=2), num(CV2_CUT, decimals=2)
    fig.update_layout(
        title=f"Clases Syntetos-Boylan: la mayoría de las piezas se vende rara vez (ADI ≥ {adi})",
        xaxis={
            "title": "ADI: meses entre ventas (log)",
            "type": "log",
            "tickvals": [ADI_CUT, 3, 5, 10, 20, 50],  # spaced enough for a phone-wide chart
            "ticktext": [adi, "3", "5", "10", "20", "50"],
        },
        yaxis={
            "title": "CV² de la cantidad (log)",
            "type": "log",
            "tickvals": [CV2_FLOOR, 0.1, CV2_CUT, 1, 5],
            "ticktext": ["0", "0,1", cv2, "1", "5"],
        },
        dragmode="lasso",
        height=460,
    )
    return _finish(fig)


def _quadrant(fig: go.Figure, x: float, y: float, text: str) -> None:
    fig.add_annotation(
        x=np.log10(x),
        y=np.log10(y),
        text=text,
        showarrow=False,
        font={"color": PALETTE["text_muted"], "size": 14},
    )


# ---------------------------------------------------------------- V2


def policy_pair(bundle: dict, sku: str, target_label: str) -> tuple[pd.Series, pd.Series]:
    """Optimised and baseline policy rows of a part for a target."""
    pbt = bundle["policy_by_target"]
    rows = pbt[(pbt["sku_id"] == sku) & (pbt["target_label"] == target_label)]
    rows = rows.set_index("strategy")
    return rows.loc["optimised"], rows.loc["normal baseline"]


def stock_point(opt: pd.Series) -> tuple[str, float]:
    """Name and value of the policy line drawn on the forecast: S for (R, S), s for (s, S)."""
    if opt["policy"] == "RS":
        return "nivel S (pedir hasta)", float(opt["order_up_to"])
    return "punto de reorden s", float(opt["level"])


def no_stock(opt: pd.Series) -> bool:
    """Level 0 for (R, S) or -1 for (s, S): the part is supplied on demand."""
    return bool(
        (opt["policy"] == "RS" and opt["level"] == 0)
        or (opt["policy"] == "sS" and opt["level"] < 0)
    )


def forecast_figure(bundle: dict, sku: str, target_label: str) -> go.Figure:
    """Last 24 months of demand, the 3-month forecast with 50/80/95 % bands and the policy line."""
    demand = bundle["demand"]
    hist = demand[demand["sku_id"] == sku].sort_values("period").tail(24)
    fc = bundle["forecasts"][bundle["forecasts"]["sku_id"] == sku].sort_values("h")
    opt, _ = policy_pair(bundle, sku, target_label)
    fc_x = list(pd.to_datetime(fc["period"]))
    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=pd.to_datetime(hist["period"]),
            y=hist["qty"],
            name="Demanda real",
            marker_color=CONTEXT_GRAY,
        )
    )
    for lo, hi, level, alpha in BANDS:
        fig.add_trace(
            go.Scatter(
                x=fc_x + fc_x[::-1],
                y=list(fc[hi]) + list(fc[lo])[::-1],
                mode="lines",
                fill="toself",
                fillcolor=f"rgba(14, 90, 92, {alpha})",
                line={"width": 0},
                name=f"Banda {level} %",
                hoverinfo="skip",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=fc_x,
            y=fc["yhat"],
            mode="lines+markers",
            name=f"Pronóstico ({fc['method'].iloc[0]})",
            line={"color": CHART[1], "width": 3},
        )
    )
    point, value = stock_point(opt)
    if not no_stock(opt):
        fig.add_hline(
            y=value,
            line_color=PALETTE["accent"],
            line_width=3,
            annotation_text=f"{point[0].upper()}{point[1:]} optimizado = {value:g}",
            annotation_position="top left",
        )
    fig.update_layout(
        title=f"{sku}: últimos 24 meses y los 3 siguientes, con el {point} optimizado",
        xaxis={"title": "Mes", "type": "date", "tickformat": "%Y-%m"},
        yaxis={"title": "Unidades", "rangemode": "tozero"},
        height=420,
    )
    return _finish(fig)


# ---------------------------------------------------------------- V3


def frontier_figure(front: pd.DataFrame, label: str) -> go.Figure:
    """Yearly cost against fill rate per target, both strategies, with the chosen target."""
    curve = front[front["target_label"] != planner.CRITERIA_LABEL].copy()
    curve["t"] = curve["target_label"].astype(float)
    curve = curve.sort_values("t")
    fig = go.Figure()
    for strategy, color in STRATEGY_COLORS.items():
        part = curve[curve["strategy"] == strategy]
        fig.add_trace(
            go.Scatter(
                x=part["fill"],
                y=part["total_cost"],
                mode="lines+markers",
                name=STRATEGY_LABEL[strategy],
                line={"color": color, "width": 3},
                text=[f"objetivo {pct(t, decimals=0)}" for t in part["t"]],
                hovertemplate="%{text}<br>fill %{x:.1%}<br>costo %{y:,.0f}<extra>"
                + STRATEGY_LABEL[strategy]
                + "</extra>",
            )
        )
    pick = front[front["target_label"] == label]
    fig.add_trace(
        go.Scatter(
            x=pick["fill"],
            y=pick["total_cost"],
            mode="markers",
            name=f"Elegido: {target_name(label)}",
            marker={"size": 16, "symbol": "diamond", "color": PALETTE["emphasis"]},
        )
    )
    fig.update_layout(
        title="Frontera eficiente: costo anual frente a fill rate (abajo a la derecha es mejor)",
        xaxis={"title": "Fill rate", "tickformat": ".0%"},
        yaxis={"title": "Costo anual", "rangemode": "tozero", "tickformat": ",.0f"},
        height=440,
    )
    return _finish(fig)


# ---------------------------------------------------------------- V4


def trajectory_figure(frames: list[pd.DataFrame], months: int) -> go.Figure:
    """Stock on hand over one simulated path per strategy, with lost sales marked."""
    fig = go.Figure()
    for ev in frames:
        strategy = ev["strategy"].iloc[0]
        color, name = STRATEGY_COLORS[strategy], STRATEGY_LABEL[strategy]
        fig.add_trace(
            go.Scatter(
                x=ev["time"] / 30,
                y=ev["on_hand"],
                mode="lines",
                line={"shape": "hv", "color": color, "width": 3},
                name=f"{name}: en bodega",
            )
        )
        lost = ev[ev["lost"] > 0]
        fig.add_trace(
            go.Scatter(
                x=lost["time"] / 30,
                y=np.zeros(len(lost)),
                mode="markers",
                marker={"symbol": "x", "size": 12, "color": color},
                cliponaxis=False,  # the crosses sit on the zero line: draw them whole
                name=f"{name}: venta perdida",
                text=[f"{v:g} unidades perdidas" for v in lost["lost"]],
            )
        )
    fig.update_layout(
        title=f"Una trayectoria simulada de {months} meses (misma demanda para ambas políticas)",
        xaxis={"title": "Mes"},
        yaxis={"title": "Unidades en bodega", "rangemode": "tozero"},
        height=380,
    )
    return _finish(fig)


def trajectory_stats(ev: pd.DataFrame, months: int) -> dict[str, float]:
    """Lost and demanded units, average stock on hand and orders of one simulated path."""
    times, stock = ev["time"].to_numpy(), ev["on_hand"].to_numpy()
    return {
        "lost": float(ev["lost"].sum()),
        "demand": float(ev.loc[ev["kind"] == "demand", "qty"].sum()),
        "avg_stock": float(np.sum(stock[:-1] * np.diff(times)) / (months * 30)),
        "orders": int((ev["kind"] == "order").sum()),
    }
