"""Smoke tests for the Streamlit app with streamlit.testing.v1.AppTest (sample bundle)."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from parts_planner.fmt import MINUS, NBSP

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"
TITLES = [
    "Datos",
    "Clasificación de la demanda",
    "Pronóstico",
    "Política de inventario",
    "Stock simulado",
    "Descarga",
]


@pytest.fixture()
def at() -> AppTest:
    """Run the app script once and return the test handle."""
    return AppTest.from_file(str(APP), default_timeout=120).run()


def _text(at: AppTest) -> str:
    return " ".join(md.value for md in at.markdown)


def _head(i: int) -> str:
    return f'<span class="pm-n">{i}</span><h2>{TITLES[i - 1]}</h2>'


def test_app_renders_every_section(at: AppTest) -> None:
    """No exception, the hero, the six numbered sections in order and tips beside each chart."""
    assert not at.exception
    text = _text(at)
    assert '<div class="pm-hero"><h1>PartsPlanner</h1>' in text
    positions = [text.index(_head(i)) for i in range(1, len(TITLES) + 1)]
    assert positions == sorted(positions)
    assert text.count("**Cómo leerlo**") == 5


def test_hero_figures_come_from_the_real_sales_test(at: AppTest) -> None:
    hero = next(md.value for md in at.markdown if md.value.startswith('<div class="pm-hero"'))
    assert f"<b>88,8{NBSP}%</b>" in hero and f"80,1{NBSP}%" in hero
    assert f"<b>{MINUS}7,3{NBSP}%</b>" in hero
    assert any("de inventario en valor" in c.value for c in at.caption)


def test_target_slider_updates_forecast_and_policy(at: AppTest) -> None:
    at.select_slider(key="target_label").set_value("0.95").run()
    assert not at.exception
    assert _text(at).count(f"95{NBSP}% para todas las piezas") >= 2  # forecast and policy


def test_real_demand_view(at: AppTest) -> None:
    at.radio(key="evaluate").set_value("real demand").run()
    assert not at.exception
    assert "(demanda real), la política optimizada cuesta" in _text(at)


def test_sku_choice_drives_the_trajectory(at: AppTest) -> None:
    box = at.selectbox(key="sku")
    sku = box.options[3].split(" ")[0]
    box.select_index(3).run()
    assert not at.exception
    assert f"Pieza {sku}, 24 meses" in _text(at)


def test_upload_mode_waits_for_a_file(at: AppTest) -> None:
    at.radio(key="source").set_value("Subir un CSV").run()
    assert not at.exception
    assert any("nunca se guarda" in i.value for i in at.info)
    text = _text(at)
    assert _head(1) in text and "Sube un CSV" in text
    assert _head(2) not in text  # stops after the data section until a file arrives


def test_plain_language_guides(at: AppTest) -> None:
    """A folded quick guide with the real-sales result, and a reading guide per chart."""
    labels = [e.label for e in at.expander]
    assert labels[0].startswith("Guía rápida")
    assert "Cómo leer y usar este gráfico" not in labels
    text = _text(at)
    assert "de cada 100 unidades que pidieron los clientes" in text
    assert "Cómo usarla, en 4 pasos" in text and "Lead time" in text
    assert "Syntetos y Boylan" in text and "Cruces (x) en cero" in text
