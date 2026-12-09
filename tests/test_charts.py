"""App charts: built from the versioned bundle, Spanish labels, Spanish number formats."""

from __future__ import annotations

import pytest

from parts_planner import charts, figures, planner
from parts_planner.config import DATA
from parts_planner.fmt import MINUS, NBSP, num, pct


@pytest.fixture(scope="module")
def bundle() -> dict:
    return planner.load_bundle(DATA / "app")


def test_spanish_number_formats() -> None:
    assert pct(0.95, decimals=0) == f"95{NBSP}%"
    assert pct(-0.275, signed=True) == f"{MINUS}27,5{NBSP}%"
    assert num(2674) == "2.674" and num(0.49, decimals=2) == "0,49"
    assert charts.target_name(planner.CRITERIA_LABEL) == "objetivos por criticidad"
    assert charts.target_short("0.9") == f"90{NBSP}%"


def test_every_chart_builds_with_spanish_labels(bundle) -> None:
    figs = figures.build(bundle)
    assert list(figs) == ["v1_clasificacion", "v2_pronostico", "v3_frontera", "v4_stock"]
    for fig in figs.values():
        assert fig.layout.separators == ",."
        assert fig.layout.title.text and fig.layout.xaxis.title.text
    names = {t.name.split(" (")[0] for t in figs["v1_clasificacion"].data}
    assert names == {"intermitente", "irregular", "suave", "errática"}
    assert {t.name for t in figs["v3_frontera"].data} >= {"Optimizada", "Baseline normal"}
    assert "demanda real" in figs["v3_frontera"].layout.title.text


def test_policy_line_names_the_review_rule(bundle) -> None:
    sku = charts.default_sku(bundle)
    opt, base = charts.policy_pair(bundle, sku, planner.CRITERIA_LABEL)
    name, value = charts.stock_point(opt)
    assert name.startswith("nivel S" if opt["policy"] == "RS" else "punto de reorden")
    fig = charts.forecast_figure(bundle, sku, planner.CRITERIA_LABEL)
    if not charts.no_stock(opt):
        assert fig.layout.annotations[0].text.endswith(f"= {value:g}")
    assert base["policy"] == "sS"
