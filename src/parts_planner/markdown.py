"""Minimal Markdown rendering for generated reports (no tabulate dependency)."""

from __future__ import annotations

import numpy as np
import pandas as pd


def _fmt(value: object) -> str:
    if isinstance(value, bool | np.bool_):
        return "yes" if value else "**no**"
    if isinstance(value, float | np.floating):
        return f"{value:.3g}" if abs(value) < 1e-3 and value != 0 else f"{value:.3f}"
    return str(value)


def md_table(df: pd.DataFrame, index_name: str | None = None) -> str:
    """Render a DataFrame as a GitHub Markdown table (no extra dependency)."""
    cols = ([index_name] if index_name else []) + [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for idx, row in df.astype(object).iterrows():  # keep ints as ints
        cells = ([str(idx)] if index_name else []) + [_fmt(v) for v in row.tolist()]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)
