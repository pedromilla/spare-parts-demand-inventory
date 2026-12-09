"""CLI entry point: python -m parts_planner {data,features,train,evaluate}."""

from __future__ import annotations

import argparse
import logging
from collections.abc import Callable

from parts_planner import (
    app_data,
    classify,
    evaluation,
    forecast,
    ingest,
    inventory,
    results,
    synth,
)


def run_evaluate() -> None:
    """Score the backtest, recommend policies, export the app bundle, refresh the results."""
    evaluation.run()
    inventory.run()
    app_data.run()
    results.run()


def run_data() -> None:
    """Ingest the real data, then generate and validate the synthetic data."""
    ingest.run()
    synth.run()


STAGES: dict[str, Callable[[], object]] = {
    "data": run_data,
    "features": classify.run,
    "train": forecast.run,
    "evaluate": run_evaluate,
}


def main(argv: list[str] | None = None) -> int:
    """Parse the stage name and run it."""
    parser = argparse.ArgumentParser(prog="parts_planner", description="Run a pipeline stage.")
    parser.add_argument("stage", choices=list(STAGES))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    STAGES[args.stage]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
