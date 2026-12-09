"""Headline results for the READMEs, the model card and the site (last part of `make evaluate`).

Reads the pipeline outputs in `data/processed/`, writes `reports/results.json` and replaces
the generated blocks of README.md, README.es.md and reports/model_card.md, so no figure in
them is typed by hand. A block sits between `<!-- results:NAME:start -->` and
`<!-- results:NAME:end -->`.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED, REPORTS, ROOT
from parts_planner.evaluation import (
    BASELINE,
    SCORED_FILE,
    apply_selection,
    paired_bootstrap,
    select,
    summarize,
    window_roles,
)
from parts_planner.inventory import (
    OOS_FILE,
    POLICY_FILE,
    InventoryConfig,
)

log = logging.getLogger(__name__)

RESULTS_FILE = "results.json"
CRITERIA = "by criticality"
OPTIMISED, NORMAL = "optimised", "normal baseline"
MINUS = chr(0x2212)  # typographic minus for the docs
NBSP = chr(0xA0)  # keeps "88,8 %" on one line


# --- numbers -------------------------------------------------------------------------------


def data_summary(processed_dir: Path) -> dict:
    """Size of the real data and how intermittent it is."""
    demand = pd.read_parquet(processed_dir / "demand.parquet")
    classes = pd.read_parquet(processed_dir / "classification.parquet")
    real = classes[classes["dataset"] == "carparts"]
    return {
        "skus": int(demand["sku_id"].nunique()),
        "first": str(demand["period"].min()),
        "last": str(demand["period"].max()),
        "months": int(demand["period"].nunique()),
        "zero_share": float((demand["qty"] == 0).mean()),
        "intermittent_or_lumpy": int(real["demand_class"].isin(["intermittent", "lumpy"]).sum()),
        "inactive": int((real["demand_class"] == "inactive").sum()),
    }


def forecast_summary(processed_dir: Path) -> dict:
    """Per-class selection vs the baseline on the evaluation windows of the backtest."""
    cols = ["sku_id", "cutoff", "h", "method", "group", "ae_s", "err_s", "pinball_s"]
    cols += ["cov50", "cov80", "cov95"]
    scored = pd.read_parquet(processed_dir / SCORED_FILE, columns=cols)
    roles = window_roles(sorted(scored["cutoff"].unique()))
    role = scored["cutoff"].map(roles)
    selection = select(scored[role == "selection"])
    ev = scored[role == "evaluation"]
    pick = summarize(apply_selection(ev, selection)).iloc[0]
    base = summarize(ev[ev["method"] == BASELINE]).iloc[0]
    boot = paired_bootstrap(ev, selection).loc["all"]
    cutoffs = sorted(ev["cutoff"].unique())

    def metrics(row: pd.Series) -> dict:
        keys = ("mase", "bias", "pinball", "cov80", "cov95")
        return {k: float(row[k]) for k in keys}

    return {
        "evaluation": {"first": cutoffs[0], "last": cutoffs[-1], "windows": len(cutoffs)},
        "horizons": int(scored["h"].max()),
        "selection": {g: str(m) for g, m in selection.items()},
        "baseline_name": f"{BASELINE}(12)",
        "baseline": metrics(base),
        "selected": metrics(pick),
        "pinball_diff": {
            "mean": float(boot["mean_diff"]),
            "ci_low": float(boot["ci_low"]),
            "ci_high": float(boot["ci_high"]),
            "relative": float(boot["relative"]),
        },
    }


def inventory_summary(processed_dir: Path, cfg: InventoryConfig) -> dict:
    """Out-of-sample replay on real demand, the baseline's best case and the policy mix."""
    oos = pd.read_parquet(processed_dir / OOS_FILE)
    demand = pd.read_parquet(processed_dir / "demand.parquet", columns=["period"])
    policy = pd.read_parquet(processed_dir / POLICY_FILE)

    def row(strategy: str) -> dict:
        r = oos[(oos["target"] == CRITERIA) & (oos["strategy"] == strategy)].iloc[0]
        return {
            "simulated_fill": float(r["simulated fill"]),
            "fill": float(r["real fill"]),
            "target_met": float(r["real target_met"]),
            "total_cost": float(r["real total_cost"]),
            "stockout_cost": float(r["real stockout_cost"]),
            "inventory_value": float(r["real inventory_value"]),
        }

    opt, base = row(OPTIMISED), row(NORMAL)
    sweep = oos[(oos["target"] != CRITERIA) & (oos["strategy"] == NORMAL)]
    best = sweep.loc[sweep["real fill"].idxmax()]
    no_stock = ((policy["policy"] == "RS") & (policy["level"] == 0)) | (
        (policy["policy"] == "sS") & (policy["level"] < 0)
    )
    first = (pd.Period(cfg.validation_as_of, "M") + 1).strftime("%Y-%m")
    return {
        "as_of": cfg.validation_as_of,
        "first": first,
        "last": str(demand["period"].max()),
        "demand_model": str(oos["demand_model"].iloc[0]),
        "targets": {k: float(v) for k, v in cfg.targets.items()},
        "optimised": opt,
        "baseline": base,
        "cost_change": opt["total_cost"] / base["total_cost"] - 1,
        "stockout_change": opt["stockout_cost"] / base["stockout_cost"] - 1,
        "inventory_change": opt["inventory_value"] / base["inventory_value"] - 1,
        "baseline_best": {
            "target": float(best["target"]),
            "fill": float(best["real fill"]),
            "total_cost": float(best["real total_cost"]),
        },
        "policy_mix": {
            "skus": len(policy),
            "RS": int(((policy["policy"] == "RS") & ~no_stock).sum()),
            "sS": int(((policy["policy"] == "sS") & ~no_stock).sum()),
            "no_stock": int(no_stock.sum()),
        },
    }


def summarize_all(processed_dir: Path = PROCESSED, cfg: InventoryConfig | None = None) -> dict:
    cfg = cfg or InventoryConfig()
    return {
        "data": data_summary(processed_dir),
        "forecast": forecast_summary(processed_dir),
        "inventory": inventory_summary(processed_dir, cfg),
    }


# --- text ----------------------------------------------------------------------------------


def pct(value: float, lang: str, signed: bool = False) -> str:
    """Percentage with one decimal: 88.8% (en) or 88,8 % (es)."""
    text = f"{value:+.1%}" if signed else f"{value:.1%}"
    if lang == "es":
        text = text.replace(".", ",").replace("%", NBSP + "%")
    return text.replace("-", MINUS)


def num(value: float, lang: str, decimals: int = 0) -> str:
    """Number with thousands separators: 192,032 (en) or 192.032 (es)."""
    text = f"{value:,.{decimals}f}"
    if lang == "es":
        text = text.replace(",", "_").replace(".", ",").replace("_", ".")
    return text


def key_result(s: dict, lang: str) -> str:
    """One-line result for the site and the profile."""
    inv = s["inventory"]
    o, b = inv["optimised"], inv["baseline"]
    cut = abs(inv["cost_change"])
    if lang == "es":
        return (
            f"Fill rate {pct(o['fill'], lang)} frente a {pct(b['fill'], lang)} del stock de "
            f"seguridad normal, con un costo total {pct(cut, lang)} menor, en demanda real "
            f"fuera de muestra ({inv['first']} a {inv['last']})."
        )
    return (
        f"Fill rate {pct(o['fill'], lang)} vs {pct(b['fill'], lang)} for the normal safety "
        f"stock at {pct(cut, lang)} lower total cost, on real out-of-sample demand "
        f"({inv['first']} to {inv['last']})."
    )


def tldr(s: dict, lang: str) -> str:
    d, f, inv = s["data"], s["forecast"], s["inventory"]
    o, b, mix = inv["optimised"], inv["baseline"], inv["policy_mix"]
    sel = f"{f['selection']['intermittent']}/{f['selection']['lumpy']}"
    fb, fs = f["baseline"], f["selected"]
    if lang == "es":
        return "\n".join(
            [
                f"- **Dolor:** en Car Parts, el {pct(d['zero_share'], lang)} de los meses-pieza "
                f"no vende nada y {num(d['intermittent_or_lumpy'], lang)} de "
                f"{num(d['skus'], lang)} piezas tienen demanda intermitente o irregular. Con "
                f"el stock de seguridad normal de manual, solo el {pct(b['target_met'], lang)} "
                f"de las piezas cumplió su fill rate objetivo fuera de muestra y las ventas "
                f"perdidas costaron {num(b['stockout_cost'], lang)} al año.",
                f"- **Modelo:** política (R, S) o (s, S) por pieza elegida por simulación Monte "
                f"Carlo contra el stock de seguridad normal, fijada con datos hasta "
                f"{inv['as_of']} y probada en la demanda real de {inv['first']} a "
                f"{inv['last']}: fill rate {pct(o['fill'], lang)} frente a "
                f"{pct(b['fill'], lang)}, costo total {pct(inv['cost_change'], lang, True)}. "
                f"En pronóstico, {sel} por clase empata con la media móvil de 12 meses "
                f"(pinball escalado {num(fs['pinball'], lang, 3)} frente a "
                f"{num(fb['pinball'], lang, 3)}).",
                f"- **Decisión:** reemplazar el stock de seguridad normal por la política "
                f"simulada: más inventario ({pct(inv['inventory_change'], lang, True)} en valor) "
                f"donde un quiebre cuesta más que mantener, y sin stock en "
                f"{num(mix['no_stock'], lang)} piezas (abastecimiento de emergencia). El "
                f"método de pronóstico no es la palanca: la política no depende de él y los "
                f"métodos empatan.",
            ]
        )
    return "\n".join(
        [
            f"- **Pain:** in Car Parts, {pct(d['zero_share'], lang)} of part-months sell "
            f"nothing and {num(d['intermittent_or_lumpy'], lang)} of {num(d['skus'], lang)} "
            f"parts have intermittent or lumpy demand. With the textbook normal safety stock, "
            f"only {pct(b['target_met'], lang)} of parts met their fill-rate target out of "
            f"sample, and lost sales cost {num(b['stockout_cost'], lang)} a year.",
            f"- **Model:** a per-part (R, S) or (s, S) policy chosen by Monte Carlo simulation "
            f"vs the normal safety stock, fixed with data up to {inv['as_of']} and tested on "
            f"real demand from {inv['first']} to {inv['last']}: fill rate "
            f"{pct(o['fill'], lang)} vs {pct(b['fill'], lang)}, total cost "
            f"{pct(inv['cost_change'], lang, True)}. For forecasting, {sel} by class ties with "
            f"a 12-month moving average (scaled pinball {num(fs['pinball'], lang, 3)} vs "
            f"{num(fb['pinball'], lang, 3)}).",
            f"- **Decision:** replace the normal safety stock with the simulated policy: more "
            f"inventory ({pct(inv['inventory_change'], lang, True)} in value) where a stockout "
            f"costs more than holding, and no stock on {num(mix['no_stock'], lang)} parts "
            f"(emergency supply). The forecasting method is not the lever: the policy does "
            f"not depend on it and the methods tie.",
        ]
    )


LABELS = {
    "en": {
        "inv_title": "Inventory policy on real demand",
        "inv_note": (
            "Policies fixed with data up to {as_of}, replayed on the real monthly demand of "
            "{first} to {last} (random demand days and lead times, 50 replicates). Fill-rate "
            "targets by criticality: A {a}, B {b_}, C {c}. Costs per year in the units of the "
            "synthetic SKU master."
        ),
        "inv_head": [
            "Strategy",
            "Fill rate",
            "Parts meeting target",
            "Total cost",
            "Stockout cost",
            "Inventory value",
        ],
        "base": "Baseline: normal safety stock, (s, S)",
        "opt": "Simulation-optimised (R, S) or (s, S)",
        "inv_after": (
            "The simulation promised {sim_o} vs {sim_b}; real demand is less kind to both. "
            "Raising the baseline's target does not close the gap: its best real fill is "
            "{best_fill} (target {best_target}) at a cost of {best_cost}."
        ),
        "fc_title": "Forecast backtest",
        "fc_note": (
            "Rolling origin, horizons 1-{h}, {n} evaluation cutoffs ({first} to {last}) not "
            "used to choose methods. Metrics scaled by each part's mean absolute monthly change."
        ),
        "fc_head": ["Method", "MASE", "Scaled pinball", "Scaled bias", "80% coverage"],
        "fc_base": "Baseline: {name}",
        "fc_pick": "Per-class selection ({methods})",
        "fc_after": (
            "Pinball difference, selection minus baseline: {mean} (95% bootstrap CI {lo} to "
            "{hi}). No detectable gain: on this data, the intermittent-demand methods do not "
            "beat a 12-month moving average."
        ),
    },
    "es": {
        "inv_title": "Política de inventario en demanda real",
        "inv_note": (
            "Políticas fijadas con datos hasta {as_of} y aplicadas a la demanda mensual real de "
            "{first} a {last} (días de demanda y lead times aleatorios, 50 réplicas). Fill rate "
            "objetivo por criticidad: A {a}, B {b_}, C {c}. Costos anuales en las unidades del "
            "maestro de SKU sintético."
        ),
        "inv_head": [
            "Estrategia",
            "Fill rate",
            "Piezas que cumplen",
            "Costo total",
            "Costo de quiebre",
            "Valor del inventario",
        ],
        "base": "Baseline: stock de seguridad normal, (s, S)",
        "opt": "Optimizada por simulación, (R, S) o (s, S)",
        "inv_after": (
            "La simulación prometía {sim_o} frente a {sim_b}; la demanda real es menos amable "
            "con ambas. Subir el objetivo del baseline no cierra la brecha: su mejor fill rate "
            "real es {best_fill} (objetivo {best_target}) con un costo de {best_cost}."
        ),
        "fc_title": "Backtest de pronóstico",
        "fc_note": (
            "Origen móvil, horizontes 1-{h}, {n} cortes de evaluación ({first} a {last}) que no "
            "se usaron para elegir métodos. Métricas escaladas por el cambio mensual absoluto "
            "medio de cada pieza."
        ),
        "fc_head": ["Método", "MASE", "Pinball escalada", "Sesgo escalado", "Cobertura 80 %"],
        "fc_base": "Baseline: {name}",
        "fc_pick": "Selección por clase ({methods})",
        "fc_after": (
            "Diferencia de pinball, selección menos baseline: {mean} (IC 95 % bootstrap {lo} a "
            "{hi}). Sin ganancia detectable: en estos datos, los métodos para demanda "
            "intermitente no superan a una media móvil de 12 meses."
        ),
    },
}


def _table(head: list[str], rows: list[list[str]]) -> str:
    lines = [
        "| " + " | ".join(head) + " |",
        "|" + "|".join(["---"] + ["--:"] * (len(head) - 1)) + "|",
    ]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def results_tables(s: dict, lang: str, level: str = "###") -> str:
    """Results vs baseline: inventory on real demand, then the forecast backtest."""
    t, inv, f = LABELS[lang], s["inventory"], s["forecast"]
    tg = {k: pct(v, lang).replace(",0", "").replace(".0", "") for k, v in inv["targets"].items()}

    def inv_row(name: str, r: dict) -> list[str]:
        return [
            name,
            pct(r["fill"], lang),
            pct(r["target_met"], lang),
            num(r["total_cost"], lang),
            num(r["stockout_cost"], lang),
            num(r["inventory_value"], lang),
        ]

    def fc_row(name: str, r: dict) -> list[str]:
        return [
            name,
            num(r["mase"], lang, 3),
            num(r["pinball"], lang, 3),
            num(r["bias"], lang, 3).replace("-", MINUS),
            pct(r["cov80"], lang),
        ]

    best = inv["baseline_best"]
    methods = ", ".join(f"{g}: {m}" for g, m in f["selection"].items())
    pd_ = f["pinball_diff"]
    sign = lambda v: f"{v:+.4f}".replace("-", MINUS).replace(".", "," if lang == "es" else ".")  # noqa: E731
    return "\n".join(
        [
            f"{level} {t['inv_title']}",
            "",
            t["inv_note"].format(
                as_of=inv["as_of"],
                first=inv["first"],
                last=inv["last"],
                a=tg["A"],
                b_=tg["B"],
                c=tg["C"],
            ),
            "",
            _table(
                t["inv_head"],
                [inv_row(t["base"], inv["baseline"]), inv_row(t["opt"], inv["optimised"])],
            ),
            "",
            t["inv_after"].format(
                sim_o=pct(inv["optimised"]["simulated_fill"], lang),
                sim_b=pct(inv["baseline"]["simulated_fill"], lang),
                best_fill=pct(best["fill"], lang),
                best_target=pct(best["target"], lang).replace(",0", "").replace(".0", ""),
                best_cost=num(best["total_cost"], lang),
            ),
            "",
            f"{level} {t['fc_title']}",
            "",
            t["fc_note"].format(
                h=f["horizons"],
                n=f["evaluation"]["windows"],
                first=f["evaluation"]["first"],
                last=f["evaluation"]["last"],
            ),
            "",
            _table(
                t["fc_head"],
                [
                    fc_row(t["fc_base"].format(name=f["baseline_name"]), f["baseline"]),
                    fc_row(t["fc_pick"].format(methods=methods), f["selected"]),
                ],
            ),
            "",
            t["fc_after"].format(
                mean=sign(pd_["mean"]), lo=sign(pd_["ci_low"]), hi=sign(pd_["ci_high"])
            ),
        ]
    )


# --- files ---------------------------------------------------------------------------------


def inject(text: str, name: str, content: str) -> str:
    """Replace the block between the start and end markers of `name` (markers kept)."""
    start, end = f"<!-- results:{name}:start -->", f"<!-- results:{name}:end -->"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if len(pattern.findall(text)) != 1:
        raise ValueError(f"expected one '{name}' results block")
    return pattern.sub(lambda _: f"{start}\n{content}\n{end}", text)


def _jsonable(value):
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, np.generic):
        return value.item()
    return value


def run(
    processed_dir: Path = PROCESSED,
    reports_dir: Path = REPORTS,
    root: Path = ROOT,
    cfg: InventoryConfig | None = None,
) -> dict:
    """Write reports/results.json and refresh the generated blocks of the docs."""
    s = summarize_all(processed_dir, cfg)
    s["key_result"] = {lang: key_result(s, lang) for lang in ("en", "es")}
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / RESULTS_FILE).write_text(
        json.dumps(_jsonable(s), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    docs = {
        root / "README.md": "en",
        root / "README.es.md": "es",
        reports_dir / "model_card.md": "en",
    }
    for path, lang in docs.items():
        if path.exists():
            refresh_doc(path, s, lang)
    log.info("wrote %s and refreshed the results blocks", RESULTS_FILE)
    return s


def refresh_doc(path: Path, s: dict, lang: str, level: str = "###") -> bool:
    """Refresh the generated blocks a document has (tldr, tables); False if it has none."""
    text = path.read_text(encoding="utf-8")
    if "<!-- results:" not in text:
        return False
    if "results:tldr:" in text:
        text = inject(text, "tldr", tldr(s, lang))
    if "results:tables:" in text:
        text = inject(text, "tables", results_tables(s, lang, level))
    path.write_text(text, encoding="utf-8", newline="\n")
    return True


def main(argv: list[str] | None = None) -> None:
    """`python -m parts_planner.results [--site PAGE]`: refresh, or fill an external page.

    With --site, the Spanish blocks of an external page (the portfolio case study) are filled
    from reports/results.json, without recomputing.
    """
    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--site", type=Path, help="external page to fill (Spanish)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if args.site is None:
        run()
        return
    s = json.loads((REPORTS / RESULTS_FILE).read_text(encoding="utf-8"))
    if not refresh_doc(args.site, s, "es"):
        raise SystemExit(f"{args.site}: no results blocks")
    log.info("filled %s", args.site)


if __name__ == "__main__":
    main()
