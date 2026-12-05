"""Deterministic sample tape. Informed flow predicts the next mid move."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from pathlib import Path

DEFAULT_SEED = 7


@dataclass(frozen=True)
class Step:
    index: int
    mid: float
    side: str | None
    qty: float
    informed: bool


def generate(
    n: int = 2000,
    seed: int = DEFAULT_SEED,
    tick: float = 0.01,
) -> tuple[float, list[Step]]:
    rng = random.Random(seed)
    latent = 100.0
    mid = 100.0
    steps: list[Step] = []
    for i in range(n):
        latent += rng.gauss(0.0, 0.03)
        upcoming = round(latent / tick) * tick
        move = upcoming - mid
        informed = False
        side: str | None = None
        qty = 0.0
        if rng.random() < 0.4 and abs(move) >= tick:
            informed = True
            side = "buy" if move > 0 else "sell"
            qty = float(rng.choice((1, 1, 2, 3)))
        elif rng.random() < 0.5:
            side = rng.choice(("buy", "sell"))
            qty = 1.0
        steps.append(Step(i, round(mid, 10), side, qty, informed))
        mid = upcoming
    return tick, steps


def save(path: Path, tick: float, steps: list[Step], seed: int) -> None:
    payload = {
        "tick": tick,
        "seed": seed,
        "steps": [
            {
                "i": s.index,
                "mid": s.mid,
                "side": s.side,
                "qty": s.qty,
                "informed": s.informed,
            }
            for s in steps
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, separators=(",", ":")))


def load(path: Path) -> tuple[float, list[Step]]:
    payload = json.loads(path.read_text())
    tick = float(payload["tick"])
    if not math.isfinite(tick) or tick <= 0:
        raise ValueError("tick must be positive")
    steps: list[Step] = []
    seen: set[int] = set()
    for row in payload["steps"]:
        side = row["side"]
        if side is not None and side not in ("buy", "sell"):
            raise ValueError(f"unknown taker side {side!r}")
        informed = row["informed"]
        if not isinstance(informed, bool):
            raise ValueError("informed must be a JSON boolean")
        index = int(row["i"])
        if index in seen:
            raise ValueError(f"duplicate step index {index}")
        seen.add(index)
        mid = float(row["mid"])
        qty = float(row["qty"])
        if not math.isfinite(mid) or not math.isfinite(qty) or qty < 0:
            raise ValueError("mid must be finite and qty non-negative")
        steps.append(Step(index, mid, side, qty, informed))
    return tick, steps
