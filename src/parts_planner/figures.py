"""Static PNGs of the app's charts for the READMEs and the portfolio (`make figures`).

Uses the same builders as the app (`charts.py`) on the sample bundle in `data/app/`. Exporting
needs kaleido and a local Chrome or Chromium; the app and the tests do not.
"""

from __future__ import annotations

import argparse
import logging
import shutil
from pathlib import Path

import plotly.graph_objects as go

from parts_planner import charts, planner
from parts_planner.config import DATA, REPORTS

log = logging.getLogger(__name__)

WIDTH = 1100  # px before the 2x scale
MONTHS = 24


def build(bundle: dict) -> dict[str, go.Figure]:
    """The four charts as the app first shows them; the frontier on real demand."""
    sku = charts.default_sku(bundle)
    label = planner.CRITERIA_LABEL
    front = bundle["frontier"]
    source = "real demand" if (front["source"] == "real demand").any() else "simulated"
    frames = [
        planner.sku_trace(bundle, sku, strategy, label, MONTHS, seed=1)
        for strategy in ("optimised", "normal baseline")
    ]
    frontier = charts.frontier_figure(front[front["source"] == source], label)
    if source == "real demand":
        v = bundle["meta"]["validation"]
        frontier.update_layout(
            title=f"Frontera en demanda real {v['first']} a {v['last']}: costo anual frente a "
            "fill rate"
        )
    return {
        "v1_clasificacion": charts.classification_figure(bundle["skus"], webgl=False),
        "v2_pronostico": charts.forecast_figure(bundle, sku, label),
        "v3_frontera": frontier,
        "v4_stock": charts.trajectory_figure(frames, MONTHS),
    }


def run(
    bundle_dir: Path = DATA / "app",
    out_dir: Path = REPORTS / "figures",
    copy_to: Path | None = None,
) -> list[Path]:
    """Write one PNG per chart (2x scale) and optionally copy them to another folder."""
    bundle = planner.load_bundle(bundle_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, fig in build(bundle).items():
        path = out_dir / f"{name}.png"
        height = int(fig.layout.height or 440)
        fig.write_image(path, width=WIDTH, height=height, scale=2)
        paths.append(path)
        if copy_to is not None:
            copy_to.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, copy_to / path.name)
    log.info("wrote %s", ", ".join(p.name for p in paths))
    return paths


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--copy-to", type=Path, help="also copy the PNGs to this folder")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    run(copy_to=args.copy_to)


if __name__ == "__main__":
    main()
