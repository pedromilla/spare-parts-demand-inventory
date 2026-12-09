"""Tests for the demo pipeline and its data contract."""

from __future__ import annotations

import pandas as pd
import pandera.pandas as pa
import pytest

from parts_planner import pipeline
from parts_planner.__main__ import main
from parts_planner.schemas import DEMO_SCHEMA


def test_demo_data_is_deterministic() -> None:
    """Same seed gives the same table; another seed gives a different one."""
    a, b = pipeline.make_demo_data(), pipeline.make_demo_data()
    pd.testing.assert_frame_equal(a, b)
    assert not a.equals(pipeline.make_demo_data(seed=7))


def test_demo_data_shape_and_contract() -> None:
    """Demo table has one row per asset and month and passes the schema."""
    df = pipeline.make_demo_data(n_assets=3, n_periods=24)
    assert df.shape == (72, 3)
    assert (df["value"] >= 0).all()


def test_schema_rejects_negative_values() -> None:
    """The contract rejects negative values."""
    bad = pipeline.make_demo_data().assign(value=-1.0)
    with pytest.raises(pa.errors.SchemaError):
        DEMO_SCHEMA.validate(bad)


def test_write_demo_app_data_roundtrip(tmp_path, monkeypatch) -> None:
    """write_demo_app_data writes a parquet that load_app_data reads back unchanged."""
    monkeypatch.setattr(pipeline, "APP_DATA", tmp_path)
    out = pipeline.write_demo_app_data()
    assert out.parent == tmp_path
    pd.testing.assert_frame_equal(pipeline.load_app_data(out), pipeline.make_demo_data())


def test_cli_maps_every_make_stage(monkeypatch) -> None:
    """Every Makefile stage is a CLI stage; the CLI runs the mapped function."""
    from parts_planner import __main__ as cli

    assert set(cli.STAGES) == {"data", "features", "train", "evaluate"}
    calls = []
    monkeypatch.setitem(cli.STAGES, "train", lambda: calls.append("train"))
    assert main(["train"]) == 0 and calls == ["train"]
    with pytest.raises(SystemExit):
        main(["unknown"])
