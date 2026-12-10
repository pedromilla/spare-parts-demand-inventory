"""Smoke tests for the Streamlit app with streamlit.testing.v1.AppTest (sample bundle)."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from parts_planner.fmt import NBSP

APP = Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py"


@pytest.fixture()
def at() -> AppTest:
    """Run the app script once and return the test handle."""
    return AppTest.from_file(str(APP), default_timeout=120).run()


def _summaries(at: AppTest) -> list[str]:
    return [md.value for md in at.markdown if md.value.startswith("**Resumen")]


def test_app_renders_every_section(at: AppTest) -> None:
    """No exception, a single h1 and the five numbered sections in order."""
    assert not at.exception
    assert len(at.title) == 1
    assert [h.value for h in at.header] == [
        "1. Datos",
        "2. Clasificación de la demanda",
        "3. Pronóstico",
        "4. Política de inventario",
        "5. Descarga",
    ]
    assert len(_summaries(at)) == 4  # one text summary per chart


def test_target_slider_updates_forecast_and_policy(at: AppTest) -> None:
    at.select_slider(key="target_label").set_value("0.95").run()
    assert not at.exception
    text = " ".join(_summaries(at))
    assert f"95{NBSP}% para todas las piezas" in text


def test_real_demand_view(at: AppTest) -> None:
    at.radio[1].set_value("real demand").run()
    assert not at.exception
    assert any("demanda real" in s for s in _summaries(at))


def test_sku_choice_drives_the_trajectory(at: AppTest) -> None:
    sku = at.selectbox[0].options[3].split(" ")[0]
    at.selectbox[0].select_index(3).run()
    assert not at.exception
    assert at.subheader[0].value == f"Stock simulado de {sku}"


def test_upload_mode_waits_for_a_file(at: AppTest) -> None:
    at.radio[0].set_value("Subir un CSV").run()
    assert not at.exception
    assert any("nunca se guarda" in i.value for i in at.info)
    assert len(at.header) == 1  # stops after the data section until a file arrives


def test_plain_language_guides(at: AppTest) -> None:
    """A quick guide on top, with the real-sales result, and a reading guide per chart."""
    labels = [e.label for e in at.expander]
    assert labels[0].startswith("Guía rápida")
    assert labels.count("Cómo leer y usar este gráfico") == 4
    text = " ".join(md.value for md in at.markdown)
    assert "de cada 100 unidades que pidieron los clientes" in text
    assert "Cómo usarla, en 4 pasos" in text and "Lead time" in text
    assert "Syntetos y Boylan" in text and "Cruces (x) en cero" in text
