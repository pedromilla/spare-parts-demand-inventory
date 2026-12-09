"""Tests for the .tsf parser and the monthly long conversion."""

from __future__ import annotations

import numpy as np
import pytest

from parts_planner.tsf import TsfError, parse_tsf, to_long_monthly

HEADER = (
    "# comment line\n"
    "@relation Demo\n"
    "@attribute series_name string\n"
    "@attribute start_timestamp date\n"
    "@frequency monthly\n"
    "@missing {missing}\n"
    "@equallength true\n"
    "@data\n"
)
SAMPLE = HEADER.format(missing="false") + (
    "T1:2001-11-01 00-00-00:0,2,0\nT2:2001-11-01 00-00-00:1,0,3\n"
)


def test_parse_header_and_series() -> None:
    """Header metadata and series rows are parsed."""
    ds = parse_tsf(SAMPLE)
    assert ds.relation == "Demo"
    assert ds.attributes == [("series_name", "string"), ("start_timestamp", "date")]
    assert (ds.frequency, ds.horizon, ds.missing, ds.equal_length) == ("monthly", None, False, True)
    assert ds.series.shape == (2, 3)
    np.testing.assert_array_equal(ds.series.loc[1, "values"], [1.0, 0.0, 3.0])
    assert str(ds.series.loc[0, "start_timestamp"].date()) == "2001-11-01"


def test_crlf_line_endings_are_supported() -> None:
    """Windows line endings parse the same as Unix ones."""
    ds = parse_tsf(SAMPLE.replace("\n", "\r\n"))
    assert ds.series.shape == (2, 3)


def test_missing_marker_becomes_nan_when_declared() -> None:
    """'?' is NaN when @missing is true."""
    ds = parse_tsf(HEADER.format(missing="true") + "T1:2001-11-01 00-00-00:1,?,2\n")
    assert np.isnan(ds.series.loc[0, "values"][1])


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("T1:2001-11-01 00-00-00:1,?,2\n", "@missing false"),
        ("T1:2001-11-01 00-00-00:1,2\nT2:2001-11-01 00-00-00:1\n", "lengths differ"),
        ("T1:1,2,3\n", "line 9: expected 3"),
        ("T1:2001-11-01 00-00-00:1,x,3\n", "non-numeric"),
        ("T1:2001-13-01 00-00-00:1,2,3\n", "bad date"),
    ],
)
def test_malformed_data_raises(body: str, message: str) -> None:
    """Data that contradicts the header or the format raises TsfError."""
    with pytest.raises(TsfError, match=message):
        parse_tsf(HEADER.format(missing="false") + body)


def test_document_without_data_section_raises() -> None:
    """A header without @data is rejected."""
    with pytest.raises(TsfError, match="@data"):
        parse_tsf("@relation X\n@attribute series_name string\n")


def test_unknown_header_tag_raises() -> None:
    """Unknown header tags are rejected with their line number."""
    with pytest.raises(TsfError, match="line 1: unknown header tag @foo"):
        parse_tsf("@foo bar\n")


def test_long_monthly_crosses_year_boundary() -> None:
    """Periods continue month by month across December."""
    long = to_long_monthly(parse_tsf(SAMPLE))
    assert long.shape == (6, 3)
    assert long["period"].tolist()[:3] == ["2001-11", "2001-12", "2002-01"]
    assert long["sku_id"].tolist() == ["T1"] * 3 + ["T2"] * 3
    assert long["qty"].tolist() == [0.0, 2.0, 0.0, 1.0, 0.0, 3.0]


def test_long_monthly_requires_monthly_frequency() -> None:
    """Non-monthly datasets are rejected."""
    with pytest.raises(TsfError, match="monthly"):
        to_long_monthly(parse_tsf(SAMPLE.replace("@frequency monthly", "@frequency weekly")))
