"""Download and parse the Car Parts dataset (Zenodo, DOI 10.5281/zenodo.4656021, CC BY 4.0)."""

from __future__ import annotations

import logging
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from parts_planner.config import PROCESSED, RAW
from parts_planner.io import download
from parts_planner.schemas import DEMAND_SCHEMA
from parts_planner.tsf import TsfDataset, parse_tsf, to_long_monthly

log = logging.getLogger(__name__)

CARPARTS_URL = (
    "https://zenodo.org/records/4656021/files/"
    "car_parts_dataset_without_missing_values.zip?download=1"
)
CARPARTS_ZIP = "car_parts_dataset_without_missing_values.zip"
CARPARTS_SHA256 = "a0b1e87e2329098837e5cfd020e16a36e30efa9a29a1fae8d1bd3603dfefcfea"
CARPARTS_MEMBER = "car_parts_dataset_without_missing_values.tsf"
DEMAND_FILE = "demand.parquet"


def download_carparts(raw_dir: Path = RAW) -> Path:
    """Download the Car Parts ZIP into raw_dir and verify its pinned SHA256."""
    return download(CARPARTS_URL, raw_dir / CARPARTS_ZIP, sha256=CARPARTS_SHA256)


def read_tsf_from_zip(zip_path: Path, member: str = CARPARTS_MEMBER) -> str:
    """Return the text of a .tsf member inside a ZIP archive."""
    with zipfile.ZipFile(zip_path) as zf:
        return zf.read(member).decode("utf-8")


def build_demand(ds: TsfDataset) -> pd.DataFrame:
    """Convert parsed monthly series into the validated long demand table."""
    long = to_long_monthly(ds)
    qty = long["qty"].to_numpy()
    if np.isnan(qty).any():
        raise ValueError("missing quantities: use the dataset version without missing values")
    if not np.array_equal(qty, np.round(qty)):
        raise ValueError("quantities must be whole units")
    long["qty"] = qty.astype("int64")
    long["sku_id"] = long["sku_id"].astype(str)
    return DEMAND_SCHEMA.validate(long)


def summarize(demand: pd.DataFrame) -> dict[str, object]:
    """Return headline figures of a demand table (for logs and reports)."""
    return {
        "rows": len(demand),
        "skus": demand["sku_id"].nunique(),
        "months": demand["period"].nunique(),
        "first_period": demand["period"].min(),
        "last_period": demand["period"].max(),
        "zero_share": round(float((demand["qty"] == 0).mean()), 4),
        "total_units": int(demand["qty"].sum()),
    }


def run(raw_dir: Path = RAW, processed_dir: Path = PROCESSED) -> Path:
    """Download, parse, validate and write processed/demand.parquet."""
    zip_path = download_carparts(raw_dir)
    demand = build_demand(parse_tsf(read_tsf_from_zip(zip_path)))
    processed_dir.mkdir(parents=True, exist_ok=True)
    out = processed_dir / DEMAND_FILE
    demand.to_parquet(out, index=False)
    log.info("wrote %s %s", out.name, summarize(demand))
    return out
