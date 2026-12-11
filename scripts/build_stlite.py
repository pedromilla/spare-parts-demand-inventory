"""Build the static stlite version of the app into build/stlite/ (for GitHub Pages).

Copies the app script, the light package modules it imports, the sample bundle and the theme
fonts next to an index.html generated from app/stlite/index.html. Python runs in the browser
with Pyodide, so statsforecast, scipy and pandera are not needed: the app only imports modules
that use numpy, pandas and plotly.
"""

from __future__ import annotations

import ast
import json
import shutil
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "parts_planner"
STLITE_VERSION = "1.14.0"
OUT = ROOT / "build" / "stlite"


def package_imports(path: Path) -> set[str]:
    """parts_planner modules imported at module level by a file (not inside functions)."""
    found = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.ImportFrom) and node.module:
            if node.module == PACKAGE:
                found |= {alias.name for alias in node.names}
            elif node.module.startswith(PACKAGE + "."):
                found.add(node.module.split(".")[1])
        elif isinstance(node, ast.Import):
            found |= {a.name.split(".")[1] for a in node.names if a.name.startswith(PACKAGE + ".")}
    return found


def app_modules(app: Path = ROOT / "app" / "streamlit_app.py") -> list[str]:
    """Every package module the app needs, following module-level imports."""
    src = ROOT / "src" / PACKAGE
    todo, seen = list(package_imports(app)), {"__init__"}
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        todo += list(package_imports(src / f"{name}.py"))
    return sorted(seen)


def _flatten(table: dict, prefix: str = "") -> dict[str, object]:
    """Nested TOML tables as dotted keys (theme.sidebar.backgroundColor); arrays stay values."""
    flat: dict[str, object] = {}
    for key, value in table.items():
        name = f"{prefix}{key}"
        if isinstance(value, dict):
            flat |= _flatten(value, name + ".")
        else:
            flat[name] = value
    return flat


def theme() -> dict[str, object]:
    """Streamlit settings from .streamlit/config.toml, flattened as section.key."""
    cfg = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    flat = _flatten(cfg)
    flat.pop("browser.gatherUsageStats", None)
    flat["client.toolbarMode"] = "viewer"
    return flat


def requirements() -> list[str]:
    """Pinned plotly from pyproject.toml (numpy, pandas and pyarrow come with Pyodide)."""
    deps = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    return [d for d in deps["dependencies"] if d.startswith("plotly==")]


def build(out: Path = OUT) -> Path:
    """Write index.html and copy the files it mounts."""
    if out.exists():
        shutil.rmtree(out)
    files: dict[str, Path] = {"streamlit_app.py": ROOT / "app" / "streamlit_app.py"}
    for name in app_modules():
        files[f"{PACKAGE}/{name}.py"] = ROOT / "src" / PACKAGE / f"{name}.py"
    for path in sorted((ROOT / "data" / "app").iterdir()):
        if path.is_file() and not path.name.startswith("."):
            files[f"data/{path.name}"] = path
    # Theme fonts: stlite's in-browser server answers app/static/* from the mounted static/.
    for path in sorted((ROOT / "app" / "static").iterdir()):
        files[f"static/{path.name}"] = path
    for target, source in files.items():
        (out / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, out / target)
    mounts = {target: {"url": f"./{target}"} for target in files}
    html = (ROOT / "app" / "stlite" / "index.html").read_text(encoding="utf-8")
    for marker, value in {
        "__STLITE_VERSION__": STLITE_VERSION,
        "__REQUIREMENTS__": json.dumps(requirements()),
        "__FILES__": json.dumps(mounts, indent=2),
        "__STREAMLIT_CONFIG__": json.dumps(theme(), indent=2),
    }.items():
        html = html.replace(marker, value)
    (out / "index.html").write_text(html, encoding="utf-8", newline="\n")
    (out / ".nojekyll").write_text("", encoding="utf-8")
    return out


if __name__ == "__main__":
    print(f"built {build()}")
