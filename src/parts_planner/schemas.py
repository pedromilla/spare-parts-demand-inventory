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
