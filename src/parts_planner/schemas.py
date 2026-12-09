"""Data contracts (pandera) for the project tables."""

from __future__ import annotations

import pandera.pandas as pa

DEMO_SCHEMA = pa.DataFrameSchema(
    {
        "asset_id": pa.Column(str, pa.Check.str_matches(r"^A\d{2}$")),
        "period": pa.Column("datetime64[ns]"),
        "value": pa.Column(float, pa.Check.ge(0)),
    },
    unique=["asset_id", "period"],
    strict=True,
    coerce=True,
)

# Long demand table: the app contract (CSV sku_id, period YYYY-MM, qty) and
# data/processed/demand.parquet. No coercion: producers must emit these dtypes.
PERIOD_REGEX = r"^\d{4}-(0[1-9]|1[0-2])$"
DEMAND_SCHEMA = pa.DataFrameSchema(
    {
        "sku_id": pa.Column(str, pa.Check.str_length(min_value=1)),
        "period": pa.Column(str, pa.Check.str_matches(PERIOD_REGEX)),
        "qty": pa.Column("int64", pa.Check.ge(0)),
    },
    unique=["sku_id", "period"],
    strict=True,
    coerce=False,
)

# Synthetic SKU master (assumed distributions; see src/parts_planner/synth.py).
SKU_MASTER_SCHEMA = pa.DataFrameSchema(
    {
        "sku_id": pa.Column(str, pa.Check.str_length(min_value=1), unique=True),
        "unit_cost": pa.Column(float, pa.Check.gt(0)),
        "criticality": pa.Column(str, pa.Check.isin(["A", "B", "C"])),
        "lead_time_mean_d": pa.Column(float, pa.Check.gt(0)),
        "lead_time_cv": pa.Column(float, [pa.Check.gt(0), pa.Check.le(1)]),
        "moq": pa.Column("int64", pa.Check.ge(1)),
    },
    strict=True,
    coerce=False,
)

DEMAND_CLASSES = ["smooth", "erratic", "intermittent", "lumpy", "insufficient"]
CLASSIFICATION_SCHEMA = pa.DataFrameSchema(
    {
        "sku_id": pa.Column(str, unique=True),
        "n_periods": pa.Column("int64", pa.Check.ge(1)),
        "n_demands": pa.Column("int64", pa.Check.ge(0)),
        "zero_share": pa.Column(float, pa.Check.in_range(0, 1)),
        "adi": pa.Column(float, pa.Check.ge(1), nullable=True),
        "cv2": pa.Column(float, pa.Check.ge(0), nullable=True),
        "mean_size": pa.Column(float, pa.Check.gt(0), nullable=True),
        "annual_qty": pa.Column(float, pa.Check.ge(0)),
        "annual_value": pa.Column(float, pa.Check.ge(0)),
        "sb_class": pa.Column(str, pa.Check.isin(DEMAND_CLASSES)),
        "inactive": pa.Column(bool),
        "demand_class": pa.Column(str, pa.Check.isin([*DEMAND_CLASSES, "inactive"])),
        "abc_class": pa.Column(str, pa.Check.isin(["A", "B", "C"])),
        "segment": pa.Column(str, pa.Check.str_matches(r"^[ABC]-[a-z]+$")),
        "as_of": pa.Column(str, pa.Check.str_matches(PERIOD_REGEX)),
    },
    strict=True,
    coerce=False,
)
