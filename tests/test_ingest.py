"""Tests for Car Parts ingestion and the demand contract (offline)."""

from __future__ import annotations

import hashlib
import zipfile

import pandas as pd
import pandera.pandas as pa
import pytest

from parts_planner import ingest
from parts_planner.config import RAW
from parts_planner.schemas import DEMAND_SCHEMA
from parts_planner.tsf import parse_tsf

TSF = (
    "@relation Car_Parts\n@attribute series_name string\n@attribute start_timestamp date\n"
    "@frequency monthly\n@missing false\n@equallength true\n@data\n"
    "T1:1998-01-01 00-00-00:0,0,2,0\nT2:1998-01-01 00-00-00:1,0,0,4\n"
)


def _zip(tmp_path, text: str = TSF):
    """Write a ZIP with the Car Parts member name and return (path, sha256)."""
    path = tmp_path / "src.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(ingest.CARPARTS_MEMBER, text)
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def test_build_demand_matches_contract() -> None:
    """Parsed series become int64 quantities that pass the contract."""
    demand = ingest.build_demand(parse_tsf(TSF))
    assert demand.shape == (8, 3)
    assert demand["qty"].dtype == "int64"
    assert demand.loc[demand["sku_id"] == "T2", "qty"].tolist() == [1, 0, 0, 4]
    assert ingest.summarize(demand) == {
        "rows": 8,
        "skus": 2,
        "months": 4,
        "first_period": "1998-01",
        "last_period": "1998-04",
        "zero_share": 0.625,
        "total_units": 7,
    }


def test_build_demand_rejects_fractional_quantities() -> None:
    """Non-integer quantities are rejected."""
    with pytest.raises(ValueError, match="whole units"):
        ingest.build_demand(parse_tsf(TSF.replace("0,0,2,0", "0,0,2.5,0")))


def test_build_demand_rejects_missing_values() -> None:
    """Missing values are rejected (the source replaces them by zeros)."""
    text = TSF.replace("@missing false", "@missing true").replace("0,0,2,0", "0,?,2,0")
    with pytest.raises(ValueError, match="missing quantities"):
        ingest.build_demand(parse_tsf(text))


@pytest.mark.parametrize(
    ("column", "value"),
    [("period", "1998-13"), ("period", "1998/01"), ("qty", -1), ("sku_id", "")],
)
def test_contract_rejects_bad_values(column: str, value: object) -> None:
    """Bad periods, negative quantities and empty ids fail the contract."""
    demand = ingest.build_demand(parse_tsf(TSF))
    demand.loc[0, column] = value
    with pytest.raises(pa.errors.SchemaError):
        DEMAND_SCHEMA.validate(demand)


def test_contract_rejects_duplicate_sku_period() -> None:
    """Each (sku_id, period) appears once."""
    demand = ingest.build_demand(parse_tsf(TSF))
    with pytest.raises(pa.errors.SchemaError):
        DEMAND_SCHEMA.validate(pd.concat([demand, demand.head(1)], ignore_index=True))


def test_read_tsf_from_zip(tmp_path) -> None:
    """The .tsf member is read back as text."""
    path, _ = _zip(tmp_path)
    assert ingest.read_tsf_from_zip(path) == TSF


def test_run_end_to_end_offline(tmp_path, monkeypatch) -> None:
    """run() downloads (file://), verifies, parses and writes demand.parquet."""
    path, digest = _zip(tmp_path)
    monkeypatch.setattr(ingest, "CARPARTS_URL", path.as_uri())
    monkeypatch.setattr(ingest, "CARPARTS_SHA256", digest)
    out = ingest.run(raw_dir=tmp_path / "raw", processed_dir=tmp_path / "processed")
    written = pd.read_parquet(out)
    pd.testing.assert_frame_equal(written, ingest.build_demand(parse_tsf(TSF)))
    DEMAND_SCHEMA.validate(written)


@pytest.mark.skipif(
    not (RAW / ingest.CARPARTS_ZIP).exists(), reason="real data not downloaded (make data)"
)
def test_real_carparts_shape() -> None:
    """The real dataset has 2674 series x 51 months, Jan-1998 to Mar-2002."""
    demand = ingest.build_demand(parse_tsf(ingest.read_tsf_from_zip(RAW / ingest.CARPARTS_ZIP)))
    summary = ingest.summarize(demand)
    assert (summary["skus"], summary["months"], summary["rows"]) == (2674, 51, 2674 * 51)
    assert (summary["first_period"], summary["last_period"]) == ("1998-01", "2002-03")
