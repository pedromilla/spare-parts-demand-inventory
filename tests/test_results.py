"""Headline results: number formats, generated doc blocks and the summary of pipeline outputs."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from parts_planner import results
from parts_planner.evaluation import BASELINE
from parts_planner.inventory import OOS_FILE, POLICY_FILE, InventoryConfig

MINUS, NBSP = chr(0x2212), chr(0xA0)


def test_number_formats_by_language() -> None:
    assert results.pct(0.8876, "en") == "88.8%"
    assert results.pct(0.8876, "es") == f"88,8{NBSP}%"
    assert results.pct(-0.073, "en", signed=True) == f"{MINUS}7.3%"
    assert results.num(192031.6, "en") == "192,032"
    assert results.num(192031.6, "es") == "192.032"
    assert results.num(0.2694, "es", 3) == "0,269"


def test_inject_replaces_exactly_one_block() -> None:
    text = "a\n<!-- results:x:start -->\nold\n<!-- results:x:end -->\nb"
    once = results.inject(text, "x", "new")
    assert once == "a\n<!-- results:x:start -->\nnew\n<!-- results:x:end -->\nb"
    assert results.inject(once, "x", "new") == once
    with pytest.raises(ValueError, match="'y'"):
        results.inject(text, "y", "new")


@pytest.fixture()
def outputs(tmp_path):
    """Minimal pipeline outputs: 3 parts, 14 backtest cutoffs, an out-of-sample table."""
    processed = tmp_path / "data" / "processed"
    processed.mkdir(parents=True)
    periods = pd.period_range("2000-01", "2002-03", freq="M").strftime("%Y-%m")
    rng = np.random.default_rng(0)
    pd.DataFrame(
        [{"sku_id": s, "period": p, "qty": int(rng.random() < 0.3)} for s in "ABC" for p in periods]
    ).to_parquet(processed / "demand.parquet", index=False)
    pd.DataFrame(
        {"sku_id": list("ABC"), "demand_class": ["intermittent", "lumpy", "inactive"]}
    ).assign(dataset="carparts").to_parquet(processed / "classification.parquet", index=False)
    rows = []
    for c in pd.period_range("2000-07", "2001-08", freq="M").strftime("%Y-%m"):
        for sku, group in [("A", "intermittent"), ("B", "lumpy")]:
            for h in (1, 2, 3):
                for method, err in [(BASELINE, 1.0), ("TSB", 0.9)]:
                    rows.append(
                        {"sku_id": sku, "cutoff": c, "h": h, "method": method, "group": group,
                         "ae_s": err, "err_s": -0.1, "pinball_s": err / 4,
                         "cov50": 0.5, "cov80": 0.8, "cov95": 0.95}
                    )  # fmt: skip
    pd.DataFrame(rows).to_parquet(processed / "backtest_scored.parquet", index=False)
    oos = []
    for target in ["by criticality", "0.9", "0.99"]:
        for strategy, fill, cost in [("optimised", 0.9, 90.0), ("normal baseline", 0.8, 100.0)]:
            bump = 0.05 if target == "0.99" else 0.0
            oos.append(
                {"target": target, "strategy": strategy, "simulated fill": fill + 0.05,
                 "real fill": fill + bump, "real target_met": fill - 0.1,
                 "real total_cost": cost, "real stockout_cost": cost / 2,
                 "real inventory_value": cost * 4, "demand_model": "bootstrap"}
            )  # fmt: skip
    pd.DataFrame(oos).to_parquet(processed / OOS_FILE, index=False)
    pd.DataFrame({"sku_id": list("ABC"), "policy": ["RS", "sS", "sS"], "level": [0.0, 2.0, -1.0]})\
        .to_parquet(processed / POLICY_FILE, index=False)  # fmt: skip
    (tmp_path / "reports").mkdir()
    block = "<!-- results:tldr:start -->\n<!-- results:tldr:end -->\n"
    block += "<!-- results:tables:start -->\n<!-- results:tables:end -->\n"
    block += "<!-- results:plain:start -->\n<!-- results:plain:end -->\n"
    (tmp_path / "README.md").write_text("# T\n" + block, encoding="utf-8")
    (tmp_path / "README.es.md").write_text("# T\n" + block, encoding="utf-8")
    return tmp_path


def test_run_summarises_outputs_and_fills_the_docs(outputs) -> None:
    kw = {"processed_dir": outputs / "data" / "processed", "reports_dir": outputs / "reports"}
    s = results.run(root=outputs, cfg=InventoryConfig(), **kw)
    inv, fc = s["inventory"], s["forecast"]
    assert (inv["first"], inv["last"]) == ("2001-01", "2002-03")
    assert inv["cost_change"] == pytest.approx(-0.1)
    assert inv["baseline_best"] == pytest.approx(
        {"target": 0.99, "fill": 0.85, "total_cost": 100.0}
    )
    assert inv["policy_mix"] == {"skus": 3, "RS": 0, "sS": 1, "no_stock": 2}
    assert fc["selection"]["intermittent"] == "TSB"
    assert fc["evaluation"]["windows"] == 2
    assert s["data"]["intermittent_or_lumpy"] == 2
    saved = json.loads((outputs / "reports" / "results.json").read_text(encoding="utf-8"))
    assert saved["key_result"]["es"].startswith(f"Fill rate 90,0{NBSP}% frente a 80,0{NBSP}%")
    en = (outputs / "README.md").read_text(encoding="utf-8")
    assert "| Simulation-optimised (R, S) or (s, S) | 90.0% |" in en
    assert "**Decision:**" in en
    es = (outputs / "README.es.md").read_text(encoding="utf-8")
    assert "**Decisión:**" in es and "Política de inventario en demanda real" in es
    assert "de cada 100 unidades que pidieron los clientes, PartsPlanner habría entregado 90" in es
    assert f"un costo anual 10,0{NBSP}% menor" in es and "**Result on real sales.**" in en
    results.run(root=outputs, cfg=InventoryConfig(), **kw)
    assert (outputs / "README.md").read_text(encoding="utf-8") == en


def test_site_option_fills_an_external_page_from_the_saved_results(
    outputs, tmp_path, monkeypatch
) -> None:
    kw = {"processed_dir": outputs / "data" / "processed", "reports_dir": outputs / "reports"}
    results.run(root=outputs, cfg=InventoryConfig(), **kw)
    monkeypatch.setattr(results, "REPORTS", outputs / "reports")
    page = tmp_path / "case.qmd"
    page.write_text((outputs / "README.es.md").read_text(encoding="utf-8"), encoding="utf-8")
    results.main(["--site", str(page)])
    assert page.read_text(encoding="utf-8") == (outputs / "README.es.md").read_text(
        encoding="utf-8"
    )
    empty = tmp_path / "empty.qmd"
    empty.write_text("# nothing to fill\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="no results blocks"):
        results.main(["--site", str(empty)])
