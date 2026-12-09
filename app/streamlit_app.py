"""PartsPlanner: classify spare-parts demand, forecast it and choose an inventory policy.

Reads the precomputed sample bundle (data/app/) or processes an uploaded CSV in memory; it
never trains a model and never stores an upload. The same file runs on Streamlit Community
Cloud and in the browser with stlite.
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from parts_planner import planner
from parts_planner.intermittency import ADI_CUT, CV2_CUT
from parts_planner.viz import CHART, CONTEXT_GRAY, PALETTE, apply_theme

HERE = Path(__file__).resolve().parent
DATA_DIRS = (HERE / "data", HERE.parent / "data" / "app")  # stlite build, repository
CLASS_COLORS = {
    "intermittent": CHART[1],
    "lumpy": CHART[0],
    "smooth": CHART[2],
    "erratic": CHART[3],
}
CV2_FLOOR = 0.01  # CV² = 0 (all demand sizes equal) is drawn at this value on the log axis
TARGETS = [planner.CRITERIA_LABEL, "0.8", "0.85", "0.9", "0.93", "0.95", "0.97", "0.98", "0.99"]
PLOTLY_CONFIG = {"displaylogo": False}

st.set_page_config(page_title="PartsPlanner", layout="wide")


@st.cache_data(show_spinner=False)
def sample_bundle() -> dict:
    """Load the precomputed Car Parts bundle once."""
    folder = next(d for d in DATA_DIRS if (d / "meta.json").exists())
    return planner.load_bundle(folder)


@st.cache_data(show_spinner="Simulating policies for the uploaded SKUs…", max_entries=3)
def upload_bundle(content: bytes, cost: float, crit: str, lt: float, cv: float, moq: int) -> dict:
    """Check and plan an uploaded CSV in memory (cached per file and assumptions)."""
    raw = pd.read_csv(io.BytesIO(content), dtype={"sku_id": str, "period": str})
    demand = planner.check_demand(raw)
    params = planner.UploadParams(
        unit_cost=cost, criticality=crit, lead_time_mean_d=lt, lead_time_cv=cv, moq=moq
    )
    return planner.plan_upload(demand, params)


def pct(x: float) -> str:
    return f"{x:.1%}"


def money(x: float) -> str:
    return f"{x:,.0f}"


def target_name(label: str) -> str:
    return (
        "criticality targets"
        if label == planner.CRITERIA_LABEL
        else f"{float(label):.0%} for every SKU"
    )


# ---------------------------------------------------------------- 1. data


def section_data() -> dict:
    st.header("1. Data")
    source = st.radio(
        "Demand data",
        ["Sample: Car Parts", "Upload a CSV"],
        horizontal=True,
        help="Long table with one row per SKU and month: sku_id, period (YYYY-MM), qty.",
    )
    sample = sample_bundle()
    if source == "Upload a CSV":
        st.info(
            "Your file is processed in memory for this session only and is never stored. "
            f"Up to {planner.MAX_UPLOAD_SKUS} SKUs and {planner.MIN_MONTHS}–{planner.MAX_MONTHS} "
            "months. Months with no row count as zero demand."
        )
        example = sample["demand"][sample["demand"]["sku_id"].isin(sample["skus"]["sku_id"][:25])]
        st.download_button(
            "Download an example CSV (25 Car Parts SKUs)",
            example.to_csv(index=False).encode(),
            "partsplanner_example.csv",
            "text/csv",
        )
        with st.expander("Assumptions for the upload (a CSV has no costs or lead times)"):
            c1, c2, c3 = st.columns(3)
            cost = c1.number_input("Unit cost", 0.01, 1e6, 40.0)
            crit = c1.selectbox("Criticality", ["A", "B", "C"], index=1)
            lt = c2.number_input("Mean lead time (days)", 1.0, 365.0, 21.0)
            cv = c2.number_input("Lead-time CV", 0.05, 1.0, 0.3)
            moq = int(c3.number_input("Minimum order quantity", 1, 1000, 1))
        file = st.file_uploader("CSV file", type="csv")
        if file is None:
            st.stop()
        try:
            bundle = upload_bundle(file.getvalue(), cost, crit, lt, cv, moq)
        except (ValueError, pd.errors.ParserError) as err:
            st.error(f"Could not use this file: {err}")
            st.stop()
    else:
        bundle = sample
        st.markdown(
            "**Car Parts** (Hyndman 2015, via the Monash forecasting archive, CC BY 4.0): monthly "
            "sales of 2,674 slow-moving car parts, January 1998 to March 2002. Unit costs, "
            "criticality, lead times and order minimums are **synthetic** (see the project's "
            "data README)."
        )
    demand = bundle["demand"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("SKUs", f"{demand['sku_id'].nunique():,}")
    c2.metric("Months", f"{demand['period'].nunique()}")
    c3.metric("Months with zero demand", pct((demand["qty"] == 0).mean()))
    c4.metric("Units sold", f"{demand['qty'].sum():,}")
    return bundle


# ---------------------------------------------------------------- 2. classification (V1)


def section_classification(bundle: dict) -> list[str]:
    st.header("2. Demand classification")
    skus = bundle["skus"]
    shown = skus[skus["demand_class"].isin(CLASS_COLORS)].copy()
    shown["cv2_plot"] = shown["cv2"].clip(lower=CV2_FLOOR)
    fig = go.Figure()
    for cls, color in CLASS_COLORS.items():
        part = shown[shown["demand_class"] == cls]
        fig.add_trace(
            go.Scattergl(
                x=part["adi"],
                y=part["cv2_plot"],
                mode="markers",
                name=f"{cls} ({len(part):,})",
                marker={"color": color, "size": 6, "opacity": 0.7},
                customdata=part["sku_id"],
                hovertemplate="%{customdata}<br>ADI %{x:.2f}<br>CV² %{y:.2f}<extra></extra>",
            )
        )
    fig.add_vline(x=ADI_CUT, line_dash="dash", line_color=PALETTE["text_muted"])
    fig.add_hline(y=CV2_CUT, line_dash="dash", line_color=PALETTE["text_muted"])
    for x, y, text in (
        (1.1, 5.0, "erratic"),
        (1.1, 0.012, "smooth"),
        (40.0, 5.0, "lumpy"),
        (40.0, 0.012, "intermittent"),
    ):
        fig.add_annotation(
            x=np.log10(x),
            y=np.log10(y),
            text=text,
            showarrow=False,
            font={"color": PALETTE["text_muted"], "size": 15},
        )
    fig.update_layout(
        title="Syntetos-Boylan classes: most parts sell rarely (ADI ≥ 1.32)",
        xaxis={
            "title": "ADI: average months between demands (log scale)",
            "type": "log",
            "tickvals": [1, ADI_CUT, 2, 5, 10, 20, 50],
            "ticktext": ["1", f"{ADI_CUT}", "2", "5", "10", "20", "50"],
        },
        yaxis={
            "title": "CV² of demand sizes (log scale)",
            "type": "log",
            "tickvals": [CV2_FLOOR, 0.1, CV2_CUT, 1, 5],
            "ticktext": ["0", "0.1", f"{CV2_CUT}", "1", "5"],
        },
        dragmode="lasso",
        legend={"title": "Class (SKUs)"},
        height=460,
    )
    event = st.plotly_chart(
        apply_theme(fig),
        width="stretch",
        theme=None,
        on_select="rerun",
        selection_mode=("lasso", "box"),
        key="v1",
        config=PLOTLY_CONFIG,
    )
    points = getattr(getattr(event, "selection", None), "points", None) or []
    selected = sorted(
        {
            p["customdata"][0] if isinstance(p["customdata"], list) else p["customdata"]
            for p in points
        }
    )
    counts = skus["demand_class"].value_counts()
    hidden = len(skus) - len(shown)
    st.markdown(
        "**Summary:** "
        + ", ".join(f"{k} {v:,}" for k, v in counts.items())
        + f". Inactive (no demand in the last 12 months) and insufficient (< 2 demands) SKUs "
        f"are not plotted ({hidden:,}). CV² = 0 is drawn at {CV2_FLOOR}. "
        + (
            f"**{len(selected):,} SKUs selected** on the chart: the forecast list and the "
            "download use them."
            if selected
            else "Draw a lasso or a box on the chart to select SKUs."
        )
    )
    with st.expander("Chart data (table)"):
        cols = ["sku_id", "demand_class", "abc_class", "adi", "cv2", "zero_share", "annual_qty"]
        st.dataframe(skus[cols], hide_index=True, width="stretch")
    return selected


# ---------------------------------------------------------------- 3. forecast (V2)


def section_forecast(bundle: dict, selected: list[str], target_label: str) -> str:
    st.header("3. Forecast")
    skus = bundle["skus"].set_index("sku_id")
    order = "annual_value" if "annual_value" in skus else "annual_qty"
    pool = skus.loc[selected] if selected else skus
    options = pool.sort_values(order, ascending=False).index.tolist()
    sku = st.selectbox(
        "SKU (sorted by yearly consumption)",
        options,
        format_func=lambda s: (
            f"{s} · {skus.at[s, 'demand_class']} · criticality {skus.at[s, 'criticality']}"
        ),
    )
    demand = bundle["demand"]
    hist = demand[demand["sku_id"] == sku].sort_values("period").tail(24)
    fc = bundle["forecasts"][bundle["forecasts"]["sku_id"] == sku].sort_values("h")
    pbt = bundle["policy_by_target"]
    pol = pbt[(pbt["sku_id"] == sku) & (pbt["target_label"] == target_label)].set_index("strategy")
    opt, base = pol.loc["optimised"], pol.loc["normal baseline"]

    hist_x = pd.to_datetime(hist["period"])
    fc_x = list(pd.to_datetime(fc["period"]))
    fig = go.Figure()
    fig.add_trace(go.Bar(x=hist_x, y=hist["qty"], name="Actual demand", marker_color=CONTEXT_GRAY))
    for lo, hi, alpha in (("q2.5", "q97.5", 0.18), ("q10", "q90", 0.30), ("q25", "q75", 0.45)):
        level = {"q2.5": 95, "q10": 80, "q25": 50}[lo]
        fig.add_trace(
            go.Scatter(
                x=fc_x + fc_x[::-1],
                y=list(fc[hi]) + list(fc[lo])[::-1],
                mode="lines",
                fill="toself",
                fillcolor=f"rgba(14, 90, 92, {alpha})",
                line={"width": 0},
                name=f"{level}% band",
                hoverinfo="skip",
            )
        )
    fig.add_trace(
        go.Scatter(
            x=fc_x,
            y=fc["yhat"],
            mode="lines+markers",
            name=f"Forecast ({fc['method'].iloc[0]})",
            line={"color": CHART[1], "width": 3},
        )
    )
    point = "order-up-to S" if opt["policy"] == "RS" else "reorder point s"
    value = opt["order_up_to"] if opt["policy"] == "RS" else opt["level"]
    if value >= 0:
        fig.add_hline(
            y=value,
            line_color=PALETTE["accent"],
            line_width=3,
            annotation_text=f"Optimised {point} = {value:g}",
            annotation_position="top left",
        )
    fig.update_layout(
        title=f"{sku}: last 24 months and the next 3, with the optimised {point}",
        xaxis={"title": "Month", "type": "date", "tickformat": "%b %Y"},
        yaxis={"title": "Units", "rangemode": "tozero"},
        height=420,
    )
    st.plotly_chart(apply_theme(fig), width="stretch", theme=None, config=PLOTLY_CONFIG)
    first = fc.iloc[0]
    lt = skus.at[sku, "lead_time_mean_d"]
    rule = (
        f"review monthly and order up to {opt['order_up_to']:g}"
        if opt["policy"] == "RS"
        else f"order {opt['order_up_to'] - opt['level']:g}+ units when stock on hand plus on "
        f"order falls to {opt['level']:g}"
    )
    if (opt["policy"] == "RS" and opt["level"] == 0) or (
        opt["policy"] == "sS" and opt["level"] < 0
    ):
        rule = "keep no stock (supply on demand)"
    st.markdown(
        f"**Summary:** {first['method']} forecasts {first['yhat']:.2f} units for {first['period']} "
        f"(80% band {first['q10']:.1f}–{first['q90']:.1f}; {bundle['meta']['band']}). "
        f"Mean lead time {lt:.0f} days. Optimised policy ({target_name(target_label)}): {rule}; "
        f"simulated fill {pct(opt['fill'])} vs {pct(base['fill'])} for the normal baseline "
        f"(s = {base['level']:g})."
    )
    with st.expander("Chart data (table)"):
        st.dataframe(fc.drop(columns=["sku_id"]), hide_index=True, width="stretch")
    return sku


# ---------------------------------------------------------------- 4. policy (V3, V4)


def section_policy(bundle: dict) -> str:
    st.header("4. Inventory policy")
    meta = bundle["meta"]
    label = st.select_slider(
        "Fill-rate target",
        TARGETS,
        value=st.session_state.get("target_label", planner.CRITERIA_LABEL),
        format_func=lambda t: (
            "by criticality" if t == planner.CRITERIA_LABEL else f"{float(t):.0%}"
        ),
        key="target_label",
    )
    sources = ["simulated"]
    if meta.get("validation"):
        sources.append("real demand")
    v = meta.get("validation") or {}
    source = st.radio(
        "Evaluate on",
        sources,
        horizontal=True,
        format_func=lambda s: (
            "Simulation (same demand model that chose the policies)"
            if s == "simulated"
            else f"Real demand {v['first']} to {v['last']} "
            f"(policies chosen with data up to {v['as_of']})"
        ),
    )
    front = bundle["frontier"]
    front = front[front["source"] == source]
    curve = front[front["target_label"] != planner.CRITERIA_LABEL].copy()
    curve["t"] = curve["target_label"].astype(float)
    curve = curve.sort_values("t")
    fig = go.Figure()
    styles = {"optimised": PALETTE["accent"], "normal baseline": CONTEXT_GRAY}
    for strategy, color in styles.items():
        part = curve[curve["strategy"] == strategy]
        fig.add_trace(
            go.Scatter(
                x=part["fill"],
                y=part["total_cost"],
                mode="lines+markers",
                name=strategy,
                line={"color": color, "width": 3},
                text=[f"target {t:.0%}" for t in part["t"]],
                hovertemplate="%{text}<br>fill %{x:.1%}<br>cost %{y:,.0f}<extra>"
                + strategy
                + "</extra>",
            )
        )
    pick = front[front["target_label"] == label].set_index("strategy")
    fig.add_trace(
        go.Scatter(
            x=pick["fill"],
            y=pick["total_cost"],
            mode="markers",
            name=f"chosen: {target_name(label)}",
            marker={"size": 16, "symbol": "diamond", "color": PALETTE["emphasis"]},
        )
    )
    fig.update_layout(
        title="Efficient frontier: yearly cost against fill rate (lower right is better)",
        xaxis={"title": "Fill rate", "tickformat": ".0%"},
        yaxis={"title": "Cost per year", "rangemode": "tozero"},
        height=440,
    )
    st.plotly_chart(apply_theme(fig), width="stretch", theme=None, config=PLOTLY_CONFIG)
    o, b = pick.loc["optimised"], pick.loc["normal baseline"]
    c1, c2, c3 = st.columns(3)
    saving = 1 - o["total_cost"] / b["total_cost"]
    c1.metric(
        "Total cost per year",
        money(o["total_cost"]),
        f"{-saving:+.1%} vs baseline",
        delta_color="inverse",
    )
    c2.metric("Fill rate", pct(o["fill"]), f"{(o['fill'] - b['fill']) * 100:+.1f} pp vs baseline")
    c3.metric(
        "Average inventory value",
        money(o["inventory_value"]),
        f"{o['inventory_value'] / b['inventory_value'] - 1:+.1%} vs baseline",
        delta_color="inverse",
    )
    note = (
        " On the simulation the optimiser is judged by the same model it optimised, so these "
        "figures are optimistic; switch to real demand for the out-of-sample check."
        if source == "simulated" and meta.get("validation")
        else ""
    )
    st.markdown(
        f"**Summary ({target_name(label)}, {source}):** optimised total cost "
        f"{money(o['total_cost'])} "
        f"vs {money(b['total_cost'])} for the normal safety-stock baseline, fill "
        f"{pct(o['fill'])} vs {pct(b['fill'])}, average inventory {money(o['inventory_value'])} "
        f"vs {money(b['inventory_value'])}." + note
    )
    with st.expander("Chart data (table)"):
        st.dataframe(front.drop(columns=["source"]), hide_index=True, width="stretch")
    return label


def section_trajectory(bundle: dict, sku: str, label: str) -> None:
    st.subheader(f"Simulated stock of {sku}")
    months = 24
    draw = st.slider("Simulation draw", 1, 20, 1, help="Another random demand and lead-time path.")
    frames = [
        planner.sku_trace(bundle, sku, strategy, label, months, seed=draw)
        for strategy in ("optimised", "normal baseline")
    ]
    fig = go.Figure()
    styles = {"optimised": PALETTE["accent"], "normal baseline": CONTEXT_GRAY}
    lines = []
    for ev in frames:
        strategy = ev["strategy"].iloc[0]
        fig.add_trace(
            go.Scatter(
                x=ev["time"] / 30,
                y=ev["on_hand"],
                mode="lines",
                line={"shape": "hv", "color": styles[strategy], "width": 3},
                name=f"{strategy}: on hand",
            )
        )
        lost = ev[ev["lost"] > 0]
        fig.add_trace(
            go.Scatter(
                x=lost["time"] / 30,
                y=np.zeros(len(lost)),
                mode="markers",
                marker={"symbol": "x", "size": 12, "color": styles[strategy]},
                name=f"{strategy}: lost sale",
                text=[f"{v:g} units lost" for v in lost["lost"]],
            )
        )
        demand = ev.loc[ev["kind"] == "demand", "qty"].sum()
        times, stock = ev["time"].to_numpy(), ev["on_hand"].to_numpy()
        avg = float(np.sum(stock[:-1] * np.diff(times)) / (months * 30))
        lines.append(
            f"{strategy}: {ev['lost'].sum():g} of {demand:g} units lost, "
            f"average stock {avg:.1f}, {int((ev['kind'] == 'order').sum())} orders"
        )
    fig.update_layout(
        title=f"One simulated path of {months} months (same demand for both policies)",
        xaxis={"title": "Month"},
        yaxis={"title": "Units on hand", "rangemode": "tozero"},
        height=380,
    )
    st.plotly_chart(apply_theme(fig), width="stretch", theme=None, config=PLOTLY_CONFIG)
    st.markdown("**Summary:** " + "; ".join(lines) + ".")
    with st.expander("Chart data (table)"):
        st.dataframe(pd.concat(frames, ignore_index=True), hide_index=True, width="stretch")


# ---------------------------------------------------------------- 5. download


def section_download(bundle: dict, selected: list[str], label: str) -> None:
    st.header("5. Download")
    pbt = bundle["policy_by_target"]
    pbt = pbt[pbt["target_label"] == label]
    opt = pbt[pbt["strategy"] == "optimised"].set_index("sku_id")
    base = pbt[pbt["strategy"] == "normal baseline"].set_index("sku_id")
    skus = bundle["skus"].set_index("sku_id")
    keep = selected or skus.index.tolist()
    out = (
        pd.DataFrame(
            {
                "demand_class": skus["demand_class"],
                "abc_class": skus["abc_class"],
                "criticality": skus["criticality"],
                "forecast_method": skus["method"],
                "policy": opt["policy"],
                "level": opt["level"],
                "order_up_to": opt["order_up_to"],
                "target_fill": opt["target"],
                "simulated_fill": opt["fill"].round(4),
                "total_cost_yr": opt["total_cost"].round(2),
                "baseline_s": base["level"],
                "baseline_S": base["order_up_to"],
                "baseline_fill": base["fill"].round(4),
                "baseline_cost_yr": base["total_cost"].round(2),
            }
        )
        .loc[keep]
        .reset_index()
    )
    st.markdown(
        f"Policy per SKU for {target_name(label)} ({len(out):,} SKUs"
        + (", chart selection" if selected else "")
        + "). `RS`: review monthly and order up to `order_up_to`; `sS`: order when stock on "
        "hand plus on order is at or below `level`. Level 0 (`RS`) or -1 (`sS`) means no stock."
    )
    st.download_button(
        "Download the policy table (CSV)",
        out.to_csv(index=False).encode(),
        "partsplanner_policy.csv",
        "text/csv",
    )


def main() -> None:
    st.title("PartsPlanner: spare-parts demand and inventory policy")
    st.markdown(
        "Most of a spare-parts catalogue sells rarely. PartsPlanner classifies each part's "
        "demand, forecasts it and picks the cheapest stocking policy that meets a fill-rate "
        "target, compared with the textbook normal safety stock. Everything shown is "
        "precomputed or simulated in memory; no model is trained here."
    )
    bundle = section_data()
    selected = section_classification(bundle)
    label = st.session_state.get("target_label", planner.CRITERIA_LABEL)
    sku = section_forecast(bundle, selected, label)
    label = section_policy(bundle)
    section_trajectory(bundle, sku, label)
    section_download(bundle, selected, label)
    st.caption(
        "Data: Car Parts, Hyndman (2015) expsmooth R package, distributed by Godahewa et al. "
        "(2020), Monash Time Series Forecasting Archive, CC BY 4.0. Costs, criticality and lead "
        "times are synthetic assumptions. Code: MIT licence."
    )


main()
