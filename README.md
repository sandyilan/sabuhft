# Problem 3 — Adversarial Market-Making Agent

One command builds nothing extra and runs the agent on the sample tape. It finishes in well under three minutes. Python 3.11+ standard library only.

```bash
make run
```

`make test` regenerates `data/sample_tape.json` (seed 7, 2000 steps) and runs the unit, edge, and invariant suite.

Without `make` (for example, on Windows PowerShell):

```powershell
$env:PYTHONPATH = "src"
python -m mm --tape data/sample_tape.json
python -m unittest discover -s tests -p "test_mm_*.py"
```

```bash
docker build -t yubi-mm .
docker run --rm yubi-mm
```

The image runs the same tape. Tests execute during `docker build`.

## What the run does

1. Write the sample tape. A latent price is a Gaussian random walk. Each step publishes the current mid, then a taker. About 40% of takers are informed and trade in the direction of the next mid. The rest are noise. The agent never receives the informed flag or the next mid.
2. Quote. The agent posts a bid and an ask from inventory and from markouts of fills it already has.
3. Match. An uninformed taker crosses only a quote within two ticks of mid. An informed taker crosses only when the quote is through the next mid they are trading ahead of. A quote pulled past that value is not filled.
4. Print equity, per-step Sharpe, fills, mean absolute inventory, mean spread, and mean markout for the agent and for a fixed one-tick baseline with the same inventory cap.

## Quote

```
reservation = mid - inventory * gamma * tick
bid = reservation - tick * (1 + buy_toxicity)
ask = reservation + tick * (1 + sell_toxicity)
```

`gamma` is 0.5. Toxicity is in ticks and is capped at 8, so a large price jump widens that side by at most 8 ticks. A buy that marks out below its price raises only `buy_toxicity`, so the bid drops and the ask stays tight enough to reduce the long. Both toxicities decay by 0.8 each step. Size is one lot, and the side that would push `|inventory|` past 8 is pulled.

## Flow

```
data/sample_tape.json
        │
        ▼
  MarketMaker.quote(mid, tick)     ← past fills and inventory only
        │
        ▼
  sim.run                          ← price-sensitive taker
        │
        ├─ invariants: bid < ask, |q| ≤ 8, fill id used once,
        │              cash = sum of signed fills
        ▼
  equity, Sharpe, markout vs NaiveQuoter
```

| Path | Role |
|---|---|
| `src/mm/strategy.py` | Quoter and fixed-spread baseline |
| `src/mm/sim.py` | Causal matching and runtime invariant checks |
| `src/mm/tape.py` | Seeded tape |
| `src/mm/__main__.py` | `make run` entrypoint |
| `tests/test_mm_unit.py` | Tick grid, skew, variance |
| `tests/test_mm_edge.py` | Cap, zero qty, oversized taker, bad inputs |
| `tests/test_mm_invariants.py` | Accounting, no double fill, no lookahead, sample-tape PnL |

The Rust and PyO3 crates under `src/` (`hftbacktest`, `hftbacktest-derive`, `py-hftbacktest`, `collector`, and `connector`) are the sabuHFT replay engine. They are not on the `make run` path.
