"""The static stlite build: light modules only, every mounted file present."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEAVY = {"scipy", "statsforecast", "pandera", "numba"}


def _build_module():
    spec = importlib.util.spec_from_file_location(
        "build_stlite", ROOT / "scripts" / "build_stlite.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_app_modules_avoid_heavy_dependencies() -> None:
    """Modules mounted in the browser import no package Pyodide lacks (at module level)."""
    build = _build_module()
    modules = build.app_modules()
    assert {"planner", "inventory", "simulate", "viz"} <= set(modules)
    assert "schemas" not in modules
    for name in modules:
        tree = ast.parse(
            (ROOT / "src" / "parts_planner" / f"{name}.py").read_text(encoding="utf-8")
        )
        roots = set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                roots |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        assert not roots & HEAVY, name


def test_build_writes_index_and_every_mounted_file(tmp_path) -> None:
    out = _build_module().build(tmp_path / "site")
    html = (out / "index.html").read_text(encoding="utf-8")
    assert not re.search(r"__[A-Z_]+__", html)
    files = json.loads(re.search(r"await load\((\{.*?\})\);", html, re.S).group(1))
    assert "streamlit_app.py" in files and "data/meta.json" in files
    for path in files:
        assert (out / path).is_file(), path
    assert '"plotly==' in html


def test_build_keeps_the_panel_theme_and_its_fonts(tmp_path) -> None:
    out = _build_module().build(tmp_path / "site")
    html = (out / "index.html").read_text(encoding="utf-8")
    config = json.loads(re.search(r"streamlitConfig: (\{.*?\n\})", html, re.S).group(1))
    assert config["theme.sidebar.backgroundColor"] == "#0E3B3D"
    assert config["server.enableStaticServing"] is True
    files = json.loads(re.search(r"await load\((\{.*?\})\);", html, re.S).group(1))
    for face in config["theme.fontFaces"]:
        mounted = face["url"].removeprefix("app/")
        assert mounted in files and (out / mounted).is_file(), face["url"]


def test_download_check_is_answered_in_the_browser(tmp_path) -> None:
    """Streamlit's render-time check of download links cannot reach stlite's server; the page
    answers it so the console stays clean (the download itself is not routed through fetch)."""
    html = (_build_module().build(tmp_path / "site") / "index.html").read_text(encoding="utf-8")
    shim, mount = (
        html.index('url.startsWith("https://stlite.invalid/media/")'),
        html.index("mount("),
    )
    assert shim < mount
