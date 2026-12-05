"""Run the agent and a fixed-spread baseline on the sample tape."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from mm.sim import RunResult, run
from mm.strategy import MarketMaker, NaiveQuoter
from mm.tape import load


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return sum(values) / len(values)


def _report(name: str, result: RunResult, markouts: list[float]) -> None:
    print(
        f"{name:16} equity={result.terminal_equity:9.4f}  "
        f"sharpe={result.sharpe():7.3f}  "
        f"fills={len(result.fills):4d}  "
        f"mean_|q|={result.mean_abs_inventory():5.2f}  "
        f"mean_spread={result.mean_spread():.4f}  "
        f"mean_markout={_mean(markouts):.5f}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Adversarial market-making agent")
    parser.add_argument(
        "--tape",
        type=Path,
        default=Path("data/sample_tape.json"),
        help="JSON tape produced by mm.tape",
    )
    args = parser.parse_args()
    tick, steps = load(args.tape)
    informed = sum(1 for s in steps if s.informed)
    print(
        f"tape={args.tape} steps={len(steps)} tick={tick} "
        f"informed_orders={informed}"
    )
    agent = MarketMaker()
    agent_run = run(agent, steps, tick)
    baseline = NaiveQuoter()
    baseline_run = run(baseline, steps, tick)
    _report("agent", agent_run, agent.markouts)
    _report("naive_baseline", baseline_run, baseline.markouts)
    if not math.isfinite(agent_run.terminal_equity):
        raise SystemExit("agent equity is not finite")


if __name__ == "__main__":
    main()
