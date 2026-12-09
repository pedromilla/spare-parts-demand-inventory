"""The CLI exposes exactly the Makefile pipeline stages."""

from __future__ import annotations

import pytest

from parts_planner.__main__ import main


def test_cli_maps_every_make_stage(monkeypatch) -> None:
    """Every Makefile stage is a CLI stage; the CLI runs the mapped function."""
    from parts_planner import __main__ as cli

    assert set(cli.STAGES) == {"data", "features", "train", "evaluate"}
    calls = []
    monkeypatch.setitem(cli.STAGES, "train", lambda: calls.append("train"))
    assert main(["train"]) == 0 and calls == ["train"]
    with pytest.raises(SystemExit):
        main(["unknown"])
