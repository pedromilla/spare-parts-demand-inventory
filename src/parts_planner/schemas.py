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
