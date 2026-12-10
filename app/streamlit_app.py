"""PartsPlanner: classify spare-parts demand, forecast it and choose an inventory policy.

Reads the precomputed sample bundle (data/app/) or processes an uploaded CSV in memory; it
never trains a model and never stores an upload. The same file runs on Streamlit Community
Cloud and in the browser with stlite. The interface is in Spanish; the charts come from
`parts_planner.charts`.
"""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd
import streamlit as st

from parts_planner import charts, guide, planner
from parts_planner.fmt import MINUS, num, pct

HERE = Path(__file__).resolve().parent
DATA_DIRS = (HERE / "data", HERE.parent / "data" / "app")  # stlite build, repository
TARGETS = [planner.CRITERIA_LABEL, "0.8", "0.85", "0.9", "0.93", "0.95", "0.97", "0.98", "0.99"]
PLOTLY_CONFIG = {"displaylogo": False}
SAMPLE, UPLOAD = "Muestra: Car Parts", "Subir un CSV"
KIND_LABEL = {"start": "inicio", "arrival": "llegada", "demand": "demanda", "order": "pedido"}

st.set_page_config(page_title="PartsPlanner", layout="wide")


@st.cache_data(show_spinner=False)
def sample_bundle() -> dict:
    """Load the precomputed Car Parts bundle once."""
    folder = next(d for d in DATA_DIRS if (d / "meta.json").exists())
    return planner.load_bundle(folder)


@st.cache_data(show_spinner="Simulando políticas para las piezas del archivo…", max_entries=3)
def upload_bundle(content: bytes, cost: float, crit: str, lt: float, cv: float, moq: int) -> dict:
    """Check and plan an uploaded CSV in memory (cached per file and assumptions)."""
    raw = pd.read_csv(io.BytesIO(content), dtype={"sku_id": str, "period": str})
    demand = planner.check_demand(raw)
    params = planner.UploadParams(
        unit_cost=cost, criticality=crit, lead_time_mean_d=lt, lead_time_cv=cv, moq=moq
    )
    return planner.plan_upload(demand, params)


def classes(series: pd.Series) -> pd.Series:
    return series.map(charts.CLASS_LABEL).fillna(series)


def strategies(series: pd.Series) -> pd.Series:
    return series.map(charts.STRATEGY_LABEL).fillna(series)


def delta(text: str) -> str:
    """Metric delta with an ASCII sign: Streamlit colours a delta by its leading '-'."""
    return text.replace(MINUS, "-")


def how_to_read(text: str) -> None:
    """The plain-language guide of a chart, folded under its title."""
    with st.expander("Cómo leer y usar este gráfico"):
        st.markdown(text)


def quick_guide(sample: dict) -> None:
    """What the app is for, why it beats the usual method, how to use it, key words."""
    demand, meta = sample["demand"], sample["meta"]
    why = [
        guide.problem(demand["sku_id"].nunique(), (demand["qty"] == 0).mean()),
        guide.TRADITIONAL["es"],
        guide.approach(meta["targets"]["B"]),
    ]
    if meta.get("validation"):
        front = sample["frontier"]
        pick = front[
            (front["source"] == "real demand") & (front["target_label"] == planner.CRITERIA_LABEL)
        ].set_index("strategy")
        why.append(
            guide.real_test(pick.loc["optimised"], pick.loc["normal baseline"], meta["validation"])
        )
    with st.expander("Guía rápida: para qué sirve, por qué conviene y cómo usarla", expanded=True):
        t1, t2, t3 = st.tabs(["Por qué conviene", "Cómo usarla", "Palabras clave"])
        t1.markdown("\n\n".join(why))
        t2.markdown(guide.HOW_TO)
        t3.markdown(guide.GLOSSARY)


def table(df: pd.DataFrame) -> None:
    with st.expander("Datos del gráfico (tabla)"):
        st.dataframe(df, hide_index=True, width="stretch")


# ---------------------------------------------------------------- 1. data


def section_data() -> dict:
    st.header("1. Datos")
    source = st.radio(
        "Datos de demanda",
        [SAMPLE, UPLOAD],
        horizontal=True,
        help="Tabla larga con una fila por pieza y mes: sku_id, period (YYYY-MM), qty.",
    )
    sample = sample_bundle()
    if source == UPLOAD:
        st.info(
            "Tu archivo se procesa en memoria solo durante esta sesión y nunca se guarda. "
            f"Hasta {planner.MAX_UPLOAD_SKUS} piezas y entre {planner.MIN_MONTHS} y "
            f"{planner.MAX_MONTHS} meses. Los meses sin fila cuentan como demanda cero."
        )
        example = sample["demand"][sample["demand"]["sku_id"].isin(sample["skus"]["sku_id"][:25])]
        st.download_button(
            "Descargar un CSV de ejemplo (25 piezas de Car Parts)",
            example.to_csv(index=False).encode(),
            "partsplanner_ejemplo.csv",
            "text/csv",
        )
        with st.expander("Supuestos para el archivo (un CSV no trae costos ni lead times)"):
            c1, c2, c3 = st.columns(3)
            cost = c1.number_input("Costo unitario", 0.01, 1e6, 40.0)
            crit = c1.selectbox("Criticidad", ["A", "B", "C"], index=1)
            lt = c2.number_input("Lead time medio (días)", 1.0, 365.0, 21.0)
            cv = c2.number_input("CV del lead time", 0.05, 1.0, 0.3)
            moq = int(c3.number_input("Cantidad mínima de pedido", 1, 1000, 1))
        file = st.file_uploader("Archivo CSV", type="csv")
        if file is None:
            st.stop()
        try:
            bundle = upload_bundle(file.getvalue(), cost, crit, lt, cv, moq)
        except (ValueError, pd.errors.ParserError) as err:
            st.error(f"No se pudo usar este archivo: {err}")
            st.stop()
    else:
        bundle = sample
        st.markdown(
            "**Car Parts** (Hyndman 2015, vía el Monash Forecasting Archive, CC BY 4.0): ventas "
            "mensuales de 2.674 repuestos de autos de baja rotación, de enero de 1998 a marzo "
            "de 2002. El costo unitario, la criticidad, el lead time y el pedido mínimo son "
            "**sintéticos** (ver el README de datos del proyecto)."
        )
    demand = bundle["demand"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Piezas", num(demand["sku_id"].nunique()))
    c2.metric("Meses", num(demand["period"].nunique()))
    c3.metric("Meses sin demanda", pct((demand["qty"] == 0).mean()))
    c4.metric("Unidades vendidas", num(demand["qty"].sum()))
    return bundle


# ---------------------------------------------------------------- 2. classification (V1)


def section_classification(bundle: dict) -> list[str]:
    st.header("2. Clasificación de la demanda")
    how_to_read(guide.CLASSIFICATION)
    skus = bundle["skus"]
    event = st.plotly_chart(
        charts.classification_figure(skus),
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
    counts = classes(skus["demand_class"]).value_counts()
    hidden = int((~skus["demand_class"].isin(charts.CLASS_COLORS)).sum())
    st.markdown(
        "**Resumen:** "
        + ", ".join(f"{k} {num(v)}" for k, v in counts.items())
        + ". Las piezas inactivas (sin demanda en los últimos 12 meses) e insuficientes "
        f"(menos de 2 demandas) no se grafican ({num(hidden)}). CV² = 0 se dibuja en "
        f"{num(charts.CV2_FLOOR, decimals=2)}. "
        + (
            f"**{num(len(selected))} piezas seleccionadas** en el gráfico: la lista del "
            "pronóstico y la descarga las usan."
            if selected
            else "Dibuja un lazo o una caja en el gráfico para seleccionar piezas."
        )
    )
    table(
        skus.assign(demand_class=classes(skus["demand_class"]))[
            ["sku_id", "demand_class", "abc_class", "adi", "cv2", "zero_share", "annual_qty"]
        ].rename(
            columns={
                "demand_class": "clase",
                "abc_class": "ABC",
                "zero_share": "meses sin demanda",
                "annual_qty": "unidades al año",
            }
        )
    )
    return selected


# ---------------------------------------------------------------- 3. forecast (V2)


def section_forecast(bundle: dict, selected: list[str], target_label: str) -> str:
    st.header("3. Pronóstico")
    how_to_read(guide.FORECAST)
    skus = bundle["skus"].set_index("sku_id")
    order = "annual_value" if "annual_value" in skus else "annual_qty"
    pool = skus.loc[selected] if selected else skus
    options = pool.sort_values(order, ascending=False).index.tolist()
    label_of = classes(skus["demand_class"])
    sku = st.selectbox(
        "Pieza (ordenadas por consumo anual)",
        options,
        format_func=lambda s: f"{s} · {label_of[s]} · criticidad {skus.at[s, 'criticality']}",
    )
    st.plotly_chart(
        charts.forecast_figure(bundle, sku, target_label),
        width="stretch",
        theme=None,
        config=PLOTLY_CONFIG,
    )
    fc = bundle["forecasts"][bundle["forecasts"]["sku_id"] == sku].sort_values("h")
    opt, base = charts.policy_pair(bundle, sku, target_label)
    first = fc.iloc[0]
    lt = skus.at[sku, "lead_time_mean_d"]
    if charts.no_stock(opt):
        rule = "no tener stock (abastecer contra pedido)"
    elif opt["policy"] == "RS":
        rule = f"revisar cada mes y pedir hasta {opt['order_up_to']:g}"
    else:
        rule = (
            f"pedir {opt['order_up_to'] - opt['level']:g} o más unidades cuando el stock en "
            f"bodega más el pedido en tránsito baje a {opt['level']:g}"
        )
    st.markdown(
        f"**Resumen:** {first['method']} pronostica {num(first['yhat'], decimals=2)} unidades "
        f"para {first['period']} (banda 80 % {num(first['q10'], decimals=1)}–"
        f"{num(first['q90'], decimals=1)}; {bundle['meta']['band']}). Lead time medio "
        f"{lt:.0f} días. Política optimizada ({charts.target_name(target_label)}): {rule}; "
        f"fill simulado {pct(opt['fill'])} frente a {pct(base['fill'])} del baseline normal "
        f"(s = {base['level']:g})."
    )
    table(
        fc.drop(columns=["sku_id"]).rename(
            columns={"period": "mes", "h": "horizonte", "method": "método", "yhat": "pronóstico"}
        )
    )
    return sku


# ---------------------------------------------------------------- 4. policy (V3, V4)


def section_policy(bundle: dict) -> str:
    st.header("4. Política de inventario")
    meta = bundle["meta"]
    targets = [float(t) for t in TARGETS if t != planner.CRITERIA_LABEL]
    how_to_read(guide.policy(meta["targets"], min(targets), max(targets)))
    label = st.select_slider(
        "Fill rate objetivo",
        TARGETS,
        value=st.session_state.get("target_label", planner.CRITERIA_LABEL),
        format_func=charts.target_short,
        key="target_label",
    )
    sources = ["simulated"]
    if meta.get("validation"):
        sources.append("real demand")
    v = meta.get("validation") or {}
    source = st.radio(
        "Evaluar con",
        sources,
        horizontal=True,
        format_func=lambda s: (
            "Simulación (el mismo modelo de demanda que eligió las políticas)"
            if s == "simulated"
            else f"Demanda real de {v['first']} a {v['last']} "
            f"(políticas elegidas con datos hasta {v['as_of']})"
        ),
    )
    front = bundle["frontier"]
    front = front[front["source"] == source]
    st.plotly_chart(
        charts.frontier_figure(front, label), width="stretch", theme=None, config=PLOTLY_CONFIG
    )
    pick = front[front["target_label"] == label].set_index("strategy")
    o, b = pick.loc["optimised"], pick.loc["normal baseline"]
    c1, c2, c3 = st.columns(3)
    c1.metric(
        "Costo total anual",
        num(o["total_cost"]),
        delta(f"{pct(o['total_cost'] / b['total_cost'] - 1, signed=True)} vs baseline"),
        delta_color="inverse",
    )
    c2.metric(
        "Fill rate",
        pct(o["fill"]),
        delta(f"{(o['fill'] - b['fill']) * 100:+.1f} pp vs baseline".replace(".", ",")),
    )
    c3.metric(
        "Valor promedio del inventario",
        num(o["inventory_value"]),
        delta(f"{pct(o['inventory_value'] / b['inventory_value'] - 1, signed=True)} vs baseline"),
        delta_color="inverse",
    )
    note = (
        " En la simulación el optimizador se evalúa con el mismo modelo que optimizó, así que "
        "estas cifras son optimistas; cambia a demanda real para la prueba fuera de muestra."
        if source == "simulated" and meta.get("validation")
        else ""
    )
    st.markdown(
        f"**Resumen ({charts.target_name(label)}, {charts.SOURCE_LABEL[source]}):** costo total "
        f"de la política optimizada {num(o['total_cost'])} frente a {num(b['total_cost'])} del "
        f"baseline de stock de seguridad normal; fill {pct(o['fill'])} frente a "
        f"{pct(b['fill'])}; inventario promedio {num(o['inventory_value'])} frente a "
        f"{num(b['inventory_value'])}." + note
    )
    table(
        front.drop(columns=["source"])
        .assign(
            target_label=front["target_label"].map(charts.target_short),
            strategy=strategies(front["strategy"]),
        )
        .rename(
            columns={
                "target_label": "objetivo",
                "strategy": "estrategia",
                "total_cost": "costo total",
                "holding_cost": "costo de mantener",
                "stockout_cost": "costo de quiebre",
                "inventory_value": "valor del inventario",
                "target_met": "piezas que cumplen",
            }
        )
    )
    return label


def section_trajectory(bundle: dict, sku: str, label: str) -> None:
    st.subheader(f"Stock simulado de {sku}")
    how_to_read(guide.TRAJECTORY)
    months = 24
    draw = st.slider(
        "Simulación", 1, 20, 1, help="Otra trayectoria aleatoria de demanda y lead time."
    )
    frames = [
        planner.sku_trace(bundle, sku, strategy, label, months, seed=draw)
        for strategy in ("optimised", "normal baseline")
    ]
    st.plotly_chart(
        charts.trajectory_figure(frames, months), width="stretch", theme=None, config=PLOTLY_CONFIG
    )
    lines = []
    for ev in frames:
        s = charts.trajectory_stats(ev, months)
        lines.append(
            f"{charts.STRATEGY_LABEL[ev['strategy'].iloc[0]].lower()}: {s['lost']:g} de "
            f"{s['demand']:g} unidades perdidas, stock promedio {num(s['avg_stock'], decimals=1)}, "
            f"{s['orders']} pedidos"
        )
    st.markdown("**Resumen:** " + "; ".join(lines) + ".")
    trace = pd.concat(frames, ignore_index=True)
    table(
        trace.assign(kind=trace["kind"].map(KIND_LABEL), strategy=strategies(trace["strategy"]))
        .assign(time=lambda d: d["time"].round(1))
        .rename(
            columns={
                "time": "día",
                "kind": "evento",
                "qty": "cantidad",
                "lost": "perdidas",
                "on_hand": "en bodega",
                "position": "posición",
                "strategy": "estrategia",
            }
        )
    )


# ---------------------------------------------------------------- 5. download


def section_download(bundle: dict, selected: list[str], label: str) -> None:
    st.header("5. Descarga")
    st.markdown(guide.DOWNLOAD)
    pbt = bundle["policy_by_target"]
    pbt = pbt[pbt["target_label"] == label]
    opt = pbt[pbt["strategy"] == "optimised"].set_index("sku_id")
    base = pbt[pbt["strategy"] == "normal baseline"].set_index("sku_id")
    skus = bundle["skus"].set_index("sku_id")
    keep = selected or skus.index.tolist()
    out = (
        pd.DataFrame(
            {
                "clase_demanda": classes(skus["demand_class"]),
                "clase_abc": skus["abc_class"],
                "criticidad": skus["criticality"],
                "metodo_pronostico": skus["method"],
                "politica": opt["policy"],
                "nivel": opt["level"],
                "pedir_hasta": opt["order_up_to"],
                "fill_objetivo": opt["target"],
                "fill_simulado": opt["fill"].round(4),
                "costo_total_anual": opt["total_cost"].round(2),
                "baseline_s": base["level"],
                "baseline_S": base["order_up_to"],
                "baseline_fill": base["fill"].round(4),
                "baseline_costo_anual": base["total_cost"].round(2),
            }
        )
        .loc[keep]
        .reset_index()
    )
    st.markdown(
        f"Política por pieza para {charts.target_name(label)} ({num(len(out))} piezas"
        + (", selección del gráfico" if selected else "")
        + "). `RS`: revisar cada mes y pedir hasta `pedir_hasta`; `sS`: pedir cuando el stock "
        "en bodega más el pedido en tránsito sea igual o menor que `nivel`. Nivel 0 (`RS`) o -1 "
        "(`sS`) significa no tener stock."
    )
    st.download_button(
        "Descargar la tabla de políticas (CSV)",
        out.to_csv(index=False).encode(),
        "partsplanner_politicas.csv",
        "text/csv",
    )


def main() -> None:
    st.title("PartsPlanner: demanda y política de inventario de repuestos")
    st.markdown(guide.INTRO)
    quick_guide(sample_bundle())
    st.caption(
        "Todo lo que se muestra está precalculado o se simula en memoria; aquí no se entrena "
        "ningún modelo."
    )
    bundle = section_data()
    selected = section_classification(bundle)
    label = st.session_state.get("target_label", planner.CRITERIA_LABEL)
    sku = section_forecast(bundle, selected, label)
    label = section_policy(bundle)
    section_trajectory(bundle, sku, label)
    section_download(bundle, selected, label)
    st.caption(
        "Datos: Car Parts, paquete R expsmooth de Hyndman (2015), distribuido por Godahewa et al. "
        "(2020), Monash Time Series Forecasting Archive, CC BY 4.0. Costos, criticidad y lead "
        "times son supuestos sintéticos. Código: licencia MIT."
    )


main()
