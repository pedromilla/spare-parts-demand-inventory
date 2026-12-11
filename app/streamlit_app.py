"""PartsPlanner: classify spare-parts demand, forecast it and choose an inventory policy.

Reads the precomputed sample bundle (data/app/) or processes an uploaded CSV in memory; it
never trains a model and never stores an upload. The same file runs on Streamlit Community
Cloud and in the browser with stlite. The interface is in Spanish; the charts come from
`parts_planner.charts`.

Layout (panel mode, docs/evaluacion-ux.md of the portfolio): a hero band with the result on
real sales, then one card per section with its conclusion first, the controls and reading tips
on the left and the chart on the right.
"""

from __future__ import annotations

import importlib
import io
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

from parts_planner import charts, fmt, guide, planner, ui, viz

# Streamlit reruns this script after a push but keeps the package's modules in memory (they live
# outside app/, so its watcher skips them): reload them so a redeploy never mixes old and new code.
for _module in (fmt, viz, guide, charts, ui):
    importlib.reload(_module)
MINUS, num, pct = fmt.MINUS, fmt.num, fmt.pct

HERE = Path(__file__).resolve().parent
DATA_DIRS = (HERE / "data", HERE.parent / "data" / "app")  # stlite build, repository
TARGETS = [planner.CRITERIA_LABEL, "0.8", "0.85", "0.9", "0.93", "0.95", "0.97", "0.98", "0.99"]
SAMPLE, UPLOAD = "Muestra: Car Parts", "Subir un CSV"
CLASS_COLUMNS = ["sku_id", "demand_class", "abc_class", "adi", "cv2", "zero_share", "annual_qty"]
KIND_LABEL = {"start": "inicio", "arrival": "llegada", "demand": "demanda", "order": "pedido"}
REPO = "https://github.com/pedromilla/spare-parts-demand-inventory"
MONTHS = 24  # simulated months in the stock trajectory
SECTIONS = [
    ("Datos", "datos"),
    ("Clasificación de la demanda", "clasificacion"),
    ("Pronóstico", "pronostico"),
    ("Política de inventario", "politica"),
    ("Stock simulado", "stock"),
    ("Descarga", "descarga"),
]
SAMPLE_TEXT = (
    "**Car Parts** (Hyndman 2015, vía el Monash Forecasting Archive, CC BY 4.0): ventas "
    "mensuales de 2.674 repuestos de autos de baja rotación, de enero de 1998 a marzo de 2002. "
    "El costo unitario, la criticidad, el lead time y el pedido mínimo son **sintéticos** (ver "
    "el README de datos del proyecto)."
)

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


def real_pick(bundle: dict) -> tuple[pd.Series, pd.Series]:
    """Optimised and baseline totals on real demand with the targets by criticality."""
    front = bundle["frontier"]
    pick = front[
        (front["source"] == "real demand") & (front["target_label"] == planner.CRITERIA_LABEL)
    ].set_index("strategy")
    return pick.loc["optimised"], pick.loc["normal baseline"]


def hero(sample: dict) -> None:
    demand, v = sample["demand"], sample["meta"]["validation"]
    o, b = real_pick(sample)
    ui.hero(
        "PartsPlanner",
        "Cuánto tener en bodega y cuándo volver a pedir cada repuesto, al menor costo que cumple "
        "una meta de servicio.",
        [
            (
                pct(o["fill"]),
                f"de las unidades pedidas se entregó al momento, frente a {pct(b['fill'])} del "
                "método tradicional",
            ),
            (
                pct(o["total_cost"] / b["total_cost"] - 1, signed=True),
                "de costo anual: mantener el stock más las ventas perdidas",
            ),
            (
                f"{num(demand['sku_id'].nunique())} repuestos",
                f"de baja rotación; {pct((demand['qty'] == 0).mean())} de los meses sin ventas",
            ),
        ],
    )
    st.caption(
        f"Prueba con ventas reales de {v['first']} a {v['last']}, con reglas fijadas con datos "
        f"hasta {v['as_of']} y metas por criticidad. A cambio guarda "
        f"{pct(o['inventory_value'] / b['inventory_value'] - 1, signed=True)} de inventario en "
        "valor. Las ventas son reales; los costos, sintéticos."
    )


def quick_guide(sample: dict) -> None:
    """What the app is for, why it beats the usual method, how to use it, key words."""
    demand, meta = sample["demand"], sample["meta"]
    why = [
        guide.problem(demand["sku_id"].nunique(), (demand["qty"] == 0).mean()),
        guide.TRADITIONAL["es"],
        guide.approach(meta["targets"]["B"]),
    ]
    if meta.get("validation"):
        o, b = real_pick(sample)
        why.append(guide.real_test(o, b, meta["validation"]))
    with st.expander("Guía rápida: para qué sirve, por qué conviene y cómo usarla"):
        t1, t2, t3 = st.tabs(["Por qué conviene", "Cómo usarla", "Palabras clave"])
        t1.markdown("\n\n".join(why))
        t2.markdown(guide.HOW_TO)
        t3.markdown(guide.GLOSSARY)


def chart_and_table(tab_names: tuple[str, str] = ("Gráfico", "Tabla")) -> tuple:
    """Chart and table as tabs, so the numbers are one click away without doubling the page."""
    return st.tabs(list(tab_names))


# ---------------------------------------------------------------- 1. data


def upload(sample: dict, head) -> dict:
    """The upload controls; stops the page until a usable file arrives."""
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
        c1, c2 = st.columns(2)
        cost = c1.number_input("Costo unitario", 0.01, 1e6, 40.0)
        crit = c1.selectbox("Criticidad", ["A", "B", "C"], index=1)
        moq = int(c1.number_input("Cantidad mínima de pedido", 1, 1000, 1))
        lt = c2.number_input("Lead time medio (días)", 1.0, 365.0, 21.0)
        cv = c2.number_input("CV del lead time", 0.05, 1.0, 0.3)
    file = st.file_uploader("Archivo CSV", type="csv")
    message = None
    if file is None:
        message = "Sube un CSV de ventas mensuales para empezar."
    else:
        try:
            return upload_bundle(file.getvalue(), cost, crit, lt, cv, moq)
        except (ValueError, pd.errors.ParserError) as err:
            st.error(f"No se pudo usar este archivo: {err}")
            message = "El archivo no se pudo usar; revisa el formato."
    with head.container():
        ui.section_head(1, "Datos", "datos", message)
    st.stop()


def section_data(sample: dict) -> dict:
    with ui.card("data"):
        head = st.empty()
        side, main = ui.columns()
        detail = (
            SAMPLE_TEXT + "\n\n**Tu propio archivo.** Un CSV largo con una fila por pieza y mes: "
            "`sku_id`, `period` (YYYY-MM) y `qty`. Se procesa en memoria y nunca se guarda."
        )
        with side, ui.side_panel("data", guide.TIPS["data"], detail):
            source = st.radio(
                "Datos de demanda",
                [SAMPLE, UPLOAD],
                key="source",
                help="Tabla larga con una fila por pieza y mes: sku_id, period (YYYY-MM), qty.",
            )
        with main:
            if source == UPLOAD:
                bundle = upload(sample, head)
            else:
                bundle = sample
                st.markdown(SAMPLE_TEXT)
            demand = bundle["demand"]
            zero = (demand["qty"] == 0).mean()
            # One line, not four metric blocks: on a phone those stack into a full screen.
            st.markdown(
                f"**{num(demand['sku_id'].nunique())}** piezas · "
                f"**{num(demand['period'].nunique())}** meses · **{pct(zero)}** de meses sin "
                f"demanda · **{num(demand['qty'].sum())}** unidades vendidas"
            )
        with head.container():
            ui.section_head(
                1,
                "Datos",
                "datos",
                f"En {ui.b(pct(zero))} de los meses una pieza no vendió nada: con esa demanda "
                "esporádica, el stock de seguridad tradicional queda corto en unas piezas y "
                "sobra en otras.",
            )
    return bundle


# ---------------------------------------------------------------- 2. classification (V1)


def section_classification(bundle: dict) -> list[str]:
    skus = bundle["skus"]
    with ui.card("classification"):
        head = st.empty()
        side, main = ui.columns()
        with (
            side,
            ui.side_panel("classification", guide.TIPS["classification"], guide.CLASSIFICATION),
        ):
            pass
        with main:
            tab_chart, tab_table = chart_and_table()
            with tab_chart:
                event = ui.plot(
                    charts.classification_figure(skus),
                    "Escala logarítmica en ambos ejes; CV² = 0 se dibuja en "
                    f"{num(charts.CV2_FLOOR, decimals=2)}.",
                    zoom=True,
                    key="v1",
                    on_select="rerun",
                    selection_mode=("lasso", "box"),
                )
            with tab_table:
                st.dataframe(
                    skus.assign(demand_class=classes(skus["demand_class"]))[CLASS_COLUMNS].rename(
                        columns={
                            "demand_class": "clase",
                            "abc_class": "ABC",
                            "zero_share": "meses sin demanda",
                            "annual_qty": "unidades al año",
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )
        points = getattr(getattr(event, "selection", None), "points", None) or []
        selected = sorted(
            {
                p["customdata"][0] if isinstance(p["customdata"], list) else p["customdata"]
                for p in points
            }
        )
        shown = skus[skus["demand_class"].isin(charts.CLASS_COLORS)]
        rare = shown["demand_class"].isin(["intermittent", "lumpy"]).mean() if len(shown) else 0
        counts = classes(shown["demand_class"]).value_counts()
        with head.container():
            ui.section_head(
                2,
                "Clasificación de la demanda",
                "clasificacion",
                f"{ui.b(pct(rare))} de las piezas graficadas se vende rara vez (intermitente o "
                "irregular): "
                + ", ".join(f"{k} {num(v)}" for k, v in counts.items())
                + f". No se grafican {num(len(skus) - len(shown))} piezas inactivas o con "
                "menos de 2 ventas. "
                + (
                    f"{ui.b(num(len(selected)) + ' piezas seleccionadas')}: el pronóstico y la "
                    "descarga usan solo esas."
                    if selected
                    else "Dibuja un lazo sobre el gráfico para elegir un grupo de piezas."
                ),
            )
    return selected


# ---------------------------------------------------------------- 3. forecast (V2)


def section_forecast(bundle: dict, selected: list[str], target_label: str) -> str:
    skus = bundle["skus"].set_index("sku_id")
    order = "annual_value" if "annual_value" in skus else "annual_qty"
    pool = skus.loc[selected] if selected else skus
    options = pool.sort_values(order, ascending=False).index.tolist()
    label_of = classes(skus["demand_class"])
    with ui.card("forecast"):
        head = st.empty()
        side, main = ui.columns()
        with side, ui.side_panel("forecast", guide.TIPS["forecast"], guide.FORECAST):
            sku = st.selectbox(
                "Pieza (ordenadas por consumo anual)",
                options,
                format_func=lambda s: (
                    f"{s} · {label_of[s]} · criticidad {skus.at[s, 'criticality']}"
                ),
                key="sku",
            )
        fc = bundle["forecasts"][bundle["forecasts"]["sku_id"] == sku].sort_values("h")
        opt, base = charts.policy_pair(bundle, sku, target_label)
        first = fc.iloc[0]
        if charts.no_stock(opt):
            rule = "no tener stock (abastecer contra pedido)"
        elif opt["policy"] == "RS":
            rule = "revisar cada mes y pedir hasta " + ui.b(f"{opt['order_up_to']:g}")
        else:
            rule = (
                f"pedir {opt['order_up_to'] - opt['level']:g} o más unidades cuando el stock en "
                "bodega más el pedido en tránsito baje a " + ui.b(f"{opt['level']:g}")
            )
        with head.container():
            ui.section_head(
                3,
                "Pronóstico",
                "pronostico",
                f"{escape(first['method'])} pronostica {ui.b(num(first['yhat'], decimals=2))} "
                f"unidades para {escape(str(first['period']))} (banda "
                f"{pct(0.8, decimals=0)} "
                f"{num(first['q10'], decimals=1)} a {num(first['q90'], decimals=1)}). Regla "
                f"optimizada ({charts.target_name(target_label)}): {rule}; fill simulado "
                f"{ui.b(pct(opt['fill']))} frente a {pct(base['fill'])} del baseline normal.",
            )
        with main:
            tab_chart, tab_table = chart_and_table()
            with tab_chart:
                ui.plot(
                    charts.forecast_figure(bundle, sku, target_label),
                    f"Lead time medio {skus.at[sku, 'lead_time_mean_d']:.0f} días; bandas: "
                    f"{bundle['meta']['band']}.",
                )
            with tab_table:
                st.dataframe(
                    fc.drop(columns=["sku_id"]).rename(
                        columns={
                            "period": "mes",
                            "h": "horizonte",
                            "method": "método",
                            "yhat": "pronóstico",
                        }
                    ),
                    hide_index=True,
                    width="stretch",
                )
    return sku


# ---------------------------------------------------------------- 4. policy (V3)


def section_policy(bundle: dict) -> str:
    meta = bundle["meta"]
    targets = [float(t) for t in TARGETS if t != planner.CRITERIA_LABEL]
    v = meta.get("validation") or {}
    with ui.card("policy"):
        head = st.empty()
        side, main = ui.columns()
        with (
            side,
            ui.side_panel(
                "policy",
                guide.TIPS["policy"],
                guide.policy(meta["targets"], min(targets), max(targets)),
            ),
        ):
            label = st.select_slider(
                "Fill rate objetivo",
                TARGETS,
                value=st.session_state.get("target_label", planner.CRITERIA_LABEL),
                format_func=charts.target_short,
                key="target_label",
            )
            sources = ["simulated"] + (["real demand"] if v else [])
            source = st.radio(
                "Evaluar con",
                sources,
                format_func=lambda s: (
                    "Simulación (el mismo modelo que eligió las reglas)"
                    if s == "simulated"
                    else f"Demanda real de {v['first']} a {v['last']} (reglas con datos hasta "
                    f"{v['as_of']})"
                ),
                key="evaluate",
            )
        front = bundle["frontier"]
        front = front[front["source"] == source]
        pick = front[front["target_label"] == label].set_index("strategy")
        o, b = pick.loc["optimised"], pick.loc["normal baseline"]
        note = (
            " En la simulación el optimizador se evalúa con el mismo modelo que lo eligió: cifras "
            "optimistas; cambia a demanda real para la prueba fuera de muestra."
            if source == "simulated" and v
            else ""
        )
        with head.container():
            ui.section_head(
                4,
                "Política de inventario",
                "politica",
                f"Con {charts.target_name(label)} ({charts.SOURCE_LABEL[source]}), la política "
                f"optimizada cuesta {ui.b(num(o['total_cost']))} al año frente a "
                f"{num(b['total_cost'])} del baseline normal, con fill {ui.b(pct(o['fill']))} "
                f"frente a {pct(b['fill'])}." + note,
            )
        with main:
            tab_chart, tab_table = chart_and_table()
            with tab_chart:
                ui.plot(
                    charts.frontier_figure(front, label),
                    "Cada punto es una meta de servicio para todo el catálogo; el rombo, la "
                    "elegida.",
                )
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
                    "Valor del inventario",
                    num(o["inventory_value"]),
                    delta(
                        f"{pct(o['inventory_value'] / b['inventory_value'] - 1, signed=True)} "
                        "vs baseline"
                    ),
                    delta_color="inverse",
                )
            with tab_table:
                st.dataframe(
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
                    ),
                    hide_index=True,
                    width="stretch",
                )
    return label


# ---------------------------------------------------------------- 5. trajectory (V4)


def section_trajectory(bundle: dict, sku: str, label: str) -> None:
    with ui.card("trajectory"):
        head = st.empty()
        side, main = ui.columns()
        with side, ui.side_panel("trajectory", guide.TIPS["trajectory"], guide.TRAJECTORY):
            draw = st.slider(
                "Simulación",
                1,
                20,
                1,
                help="Otra trayectoria aleatoria de demanda y lead time.",
                key="draw",
            )
        frames = [
            planner.sku_trace(bundle, sku, strategy, label, MONTHS, seed=draw)
            for strategy in ("optimised", "normal baseline")
        ]
        lines = []
        for ev in frames:
            s = charts.trajectory_stats(ev, MONTHS)
            lost = ui.b(f"{s['lost']:g}")
            lines.append(
                f"{charts.STRATEGY_LABEL[ev['strategy'].iloc[0]]}: {lost} de {s['demand']:g} "
                f"unidades perdidas, stock promedio {num(s['avg_stock'], decimals=1)}, "
                f"{s['orders']} pedidos"
            )
        with head.container():
            ui.section_head(
                5,
                "Stock simulado",
                "stock",
                f"Pieza {escape(sku)}, {MONTHS} meses con la misma demanda para las dos reglas. "
                + "; ".join(lines)
                + ".",
            )
        with main:
            trace = pd.concat(frames, ignore_index=True)
            tab_chart, tab_table = chart_and_table()
            with tab_chart:
                ui.plot(charts.trajectory_figure(frames, MONTHS))
            with tab_table:
                st.dataframe(
                    trace.assign(
                        kind=trace["kind"].map(KIND_LABEL), strategy=strategies(trace["strategy"])
                    )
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
                    ),
                    hide_index=True,
                    width="stretch",
                )


# ---------------------------------------------------------------- 6. download


def section_download(bundle: dict, selected: list[str], label: str) -> None:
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
    with ui.card("download"):
        ui.section_head(
            6,
            "Descarga",
            "descarga",
            f"La regla de pedido de {ui.b(num(len(out)) + ' piezas')} para "
            f"{charts.target_name(label)}"
            + (", solo la selección del gráfico" if selected else "")
            + ", lista para una planilla o el sistema de compras.",
        )
        side, main = ui.columns()
        with side:
            st.download_button(
                "Descargar la tabla de políticas (CSV)",
                out.to_csv(index=False).encode(),
                "partsplanner_politicas.csv",
                "text/csv",
                type="primary",
                width="stretch",
            )
        with main:
            st.markdown(
                "Una fila por pieza. `RS`: revisar cada mes y pedir hasta `pedir_hasta`; `sS`: "
                "pedir cuando el stock en bodega más el pedido en tránsito sea igual o menor que "
                "`nivel`. Nivel 0 (`RS`) o -1 (`sS`) significa no tener stock. Las columnas "
                "`baseline_*` traen la regla del método tradicional para comparar."
            )


def main() -> None:
    sample = sample_bundle()
    ui.page_style()
    ui.sidebar(
        "PartsPlanner",
        "Demanda y política de inventario de repuestos.",
        SECTIONS,
        "**Datos.** Car Parts (CC BY 4.0): ventas reales de repuestos. Costos, criticidad y lead "
        "times son sintéticos. Todo se precalcula o se simula en memoria; aquí no se entrena "
        f"ningún modelo.\n\n[Código]({REPO}) · [Portafolio](https://pedromilla.github.io)",
    )
    hero(sample)
    quick_guide(sample)
    bundle = section_data(sample)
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
