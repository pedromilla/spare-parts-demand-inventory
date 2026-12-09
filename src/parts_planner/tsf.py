"""Parser for the Monash Time Series Forecasting Repository .tsf format."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

MISSING_MARKER = "?"
TIMESTAMP_FORMAT = "%Y-%m-%d %H-%M-%S"
ATTRIBUTE_KINDS = {"string", "numeric", "date"}


class TsfError(ValueError):
    """Raised when a .tsf document is malformed."""


@dataclass(frozen=True)
class TsfDataset:
    """Parsed .tsf content: header metadata plus one row per series."""

    relation: str
    attributes: list[tuple[str, str]]
    frequency: str | None
    horizon: int | None
    missing: bool
    equal_length: bool
    series: pd.DataFrame  # one column per attribute plus "values" (float arrays)


def _parse_bool(value: str, line_no: int) -> bool:
    """Parse a true/false header value."""
    if value.lower() not in {"true", "false"}:
        raise TsfError(f"line {line_no}: expected true/false, got {value!r}")
    return value.lower() == "true"


def _parse_values(raw: str, line_no: int) -> np.ndarray:
    """Parse comma-separated values; the missing marker becomes NaN."""
    try:
        return np.array(
            [np.nan if v == MISSING_MARKER else float(v) for v in raw.split(",")], dtype=float
        )
    except ValueError as exc:
        raise TsfError(f"line {line_no}: non-numeric value in series") from exc


def _parse_series(line: str, attributes: list[tuple[str, str]], line_no: int) -> list[object]:
    """Split one @data line into attribute values and a float array."""
    parts = line.split(":")
    if len(parts) != len(attributes) + 1:
        raise TsfError(
            f"line {line_no}: expected {len(attributes) + 1} ':'-separated fields, got {len(parts)}"
        )
    row: list[object] = []
    for (name, kind), value in zip(attributes, parts[:-1], strict=True):
        try:
            if kind == "date":
                row.append(pd.to_datetime(value, format=TIMESTAMP_FORMAT))
            elif kind == "numeric":
                row.append(float(value))
            else:
                row.append(value)
        except ValueError as exc:
            raise TsfError(f"line {line_no}: bad {kind} for attribute {name!r}") from exc
    row.append(_parse_values(parts[-1], line_no))
    return row


def _parse_header(tag: str, rest: str, line_no: int, meta: dict, attributes: list) -> None:
    """Apply one header tag (@relation, @attribute, ...) to the metadata."""
    if tag == "attribute":
        name, _, kind = rest.partition(" ")
        if kind not in ATTRIBUTE_KINDS:
            raise TsfError(f"line {line_no}: unsupported attribute type {kind!r}")
        attributes.append((name, kind))
    elif tag in {"relation", "frequency"}:
        meta[tag] = rest
    elif tag == "horizon":
        meta["horizon"] = int(rest)
    elif tag in {"missing", "equallength"}:
        meta[tag] = _parse_bool(rest, line_no)
    else:
        raise TsfError(f"line {line_no}: unknown header tag @{tag}")


def parse_tsf(text: str) -> TsfDataset:
    """Parse a .tsf document (comments, header and @data section)."""
    meta: dict = {"relation": "", "frequency": None, "horizon": None}
    meta |= {"missing": False, "equallength": False}
    attributes: list[tuple[str, str]] = []
    rows: list[list[object]] = []
    in_data = False
    for line_no, raw in enumerate(text.splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if in_data:
            rows.append(_parse_series(line, attributes, line_no))
            continue
        if not line.startswith("@"):
            raise TsfError(f"line {line_no}: expected a header tag, got {line[:30]!r}")
        tag, _, rest = line[1:].partition(" ")
        if tag.lower() == "data":
            in_data = True
        else:
            _parse_header(tag.lower(), rest.strip(), line_no, meta, attributes)
    if not in_data or not attributes:
        raise TsfError("document needs @attribute declarations and a @data section")
    series = pd.DataFrame(rows, columns=[name for name, _ in attributes] + ["values"])
    _check_declared_properties(series, meta)
    return TsfDataset(
        relation=meta["relation"],
        attributes=attributes,
        frequency=meta["frequency"],
        horizon=meta["horizon"],
        missing=meta["missing"],
        equal_length=meta["equallength"],
        series=series,
    )


def _check_declared_properties(series: pd.DataFrame, meta: dict) -> None:
    """Fail if the data contradicts @equallength or @missing."""
    lengths = series["values"].map(len)
    if meta["equallength"] and lengths.nunique() > 1:
        raise TsfError("@equallength true but series lengths differ")
    has_nan = series["values"].map(lambda v: bool(np.isnan(v).any()))
    if not meta["missing"] and has_nan.any():
        raise TsfError(f"@missing false but {MISSING_MARKER!r} found")


def to_long_monthly(
    ds: TsfDataset, id_col: str = "series_name", start_col: str = "start_timestamp"
) -> pd.DataFrame:
    """Expand monthly series into a long table with sku_id, period (YYYY-MM) and qty."""
    if ds.frequency != "monthly":
        raise TsfError(f"expected monthly frequency, got {ds.frequency!r}")
    lengths = ds.series["values"].map(len).to_numpy()
    start = pd.DatetimeIndex(ds.series[start_col])
    first_month = np.repeat(start.year * 12 + start.month - 1, lengths)
    offsets = np.concatenate([np.arange(n) for n in lengths])
    months = first_month + offsets
    return pd.DataFrame(
        {
            "sku_id": np.repeat(ds.series[id_col].to_numpy(), lengths),
            "period": [f"{m // 12:04d}-{m % 12 + 1:02d}" for m in months],
            "qty": np.concatenate(ds.series["values"].to_list()),
        }
    )
