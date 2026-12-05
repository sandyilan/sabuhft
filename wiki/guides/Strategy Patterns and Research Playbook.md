---
title: Strategy Patterns and Research Playbook
type: guide
tags:
  - hftbacktest
  - strategies
  - market-making
  - research
  - debugging
status: current
updated: 2026-12-04
sources:
  - README.rst
  - docs/migration2.rst
  - docs/debugging_backtesting_and_live_discrepancies.rst
  - docs/jit_compilation_overhead.rst
  - examples/example.py
  - hftbacktest/examples/algo.rs
  - hftbacktest/examples/gridtrading_backtest.rs
  - hftbacktest/examples/gridtrading_live.rs
  - hftbacktest/examples/5_backtest.py
  - hftbacktest/examples/6_gridsearch.py
---

# Strategy Patterns and Research Playbook

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Exchange and Queue Fill Models]], [[Python Bindings and Numba FFI]]

Across the Rust examples (`hftbacktest/examples/`) and 22+ Jupyter notebooks (`examples/`), `hftbacktest` establishes recurring implementation patterns for high-frequency market making, pricing models, and performance tuning.

## Canonical Strategy Loop Anatomy

Both Python `@njit` functions (`examples/example.py`) and generic Rust functions (`algo::gridtrading<MD, I, R>` in `hftbacktest/examples/algo.rs`) follow the same structure:

1. **Loop via `hbt.elapse(interval_ns) == 0`** (v2 breaking change from v1 boolean `True`; see `docs/migration2.rst`) or event-driven **`wait_next_feed(include_order_resp, timeout)`**.
2. **Record metrics**: `recorder.record(hbt)` periodically (e.g., every 10 ticks = 1s in `algo.rs`).
3. **Housekeeping**: Call `hbt.clear_inactive_orders(asset_no)` (or `ALL_ASSETS` / `None`) before inspecting `hbt.orders(asset_no)` so `Filled` / `Canceled` / `Expired` orders do not accumulate.
4. **Compute quotes from depth + alpha + inventory risk**:
   - Check validity (`best_bid_tick != INVALID_MIN && best_ask_tick != INVALID_MAX` or finite `mid_price`).
   - Optionally model strategy compute latency with `hbt.elapse_bt(compute_ns)` (ignored in `LiveBot`).
5. **Reconcile resting orders**:
   - A popular zero-allocation pattern uses **tick price as `order_id`** (`order_id = bid_price_tick` when holding at most one order per price level), making grid diffs O(grid_num).
   - Check `order.cancellable()` (`status` active and `req == NONE`) before calling `hbt.cancel(...)`, and avoid duplicate `order_id`s across active/pending orders.
6. **Submit with `wait=False` and batch-synchronize** with `wait_order_response(asset_no, last_order_id, timeout)` when needed.

## Key Strategy & Research Themes in `examples/`

| Topic | Representative Notebook / Example | Core Concepts Covered |
| :--- | :--- | :--- |
| **Grid Trading & GLFT** | `High-Frequency Grid Trading.ipynb`, `GLFT Market Making Model and Grid Trading.ipynb`, `High-Frequency Grid Trading - Simplified from GLFT.ipynb`, `algo.rs` | Reservation price with linear/GLFT inventory skew, `min_grid_step` quantization to stabilize resting queue positions, cross-exchange comparison (Binance Futures vs Bybit) |
| **Alpha-Driven Pricing** | `Pricing Framework.ipynb`, `Market Making with Alpha - Order Book Imbalance.ipynb`, `Basis.ipynb`, `APT.ipynb` | Fair value = `mid_price` (or correlated leader + basis/cost) `+ a * forecast - b * risk`; OBI, multi-factor MLR across `BTCUSDT`/`BTCFDUSD`, statistical arbitrage |
| **Large-Tick Queue MM** | `Queue-Based Market Making in Large Tick Size Assets.ipynb` | Book pressure, trade impulse, queue-position-based quoting |
| **Multi-Asset & Scale** | `Making Multiple Markets.ipynb`, `gridtrading_256assets.ipynb`, `5_backtest.py`, `6_gridsearch.py` | Multi-asset backtesting vs multiprocessing over Rust `gridtrading_backtest_args` CLI binaries for 256-asset sweeps and parameter grids |
| **Execution & Acceleration** | `Impact of Order Latency.ipynb`, `Level-3 Backtesting.ipynb`, `Fusing Depth Data.ipynb`, `Accelerated Backtesting.ipynb` | Latency sensitivity, L3 MBO FIFO simulation, multi-feed fusion, preprocessed accelerated replay |
| **Risk & Custom Feeds** | `Risk Mitigation through Price Protection in Extreme Market Conditions.ipynb`, `Integrating Custom Data.ipynb`, `custom_evhandling.rs` | Extreme move protection, custom `ival`/`fval` event fields, custom `Processor` event handlers |

## Debugging Backtest vs. Live Discrepancies (`docs/debugging_backtesting_and_live_discrepancies.rst`)

When live trading diverges from backtesting, `hftbacktest` recommends plotting live and backtest **equity curve, position, alpha, and quote prices** together and checking two root causes first:

1. **Latency mismatch**:
   - Collect feed data from the live trading host so `local_ts - exch_ts` matches real network conditions.
   - Measure live order entry/response latencies via `LiveBotBuilder::order_recv_hook` (as in `hftbacktest/examples/logging_order_latency.rs`) or by submitting/canceling far-from-mid probe orders and feeding those logs into `IntpOrderLatency`.
2. **Queue model & market impact**:
   - Tune `PowerProbQueueFunc` / `PowerProbQueueFunc2` / `PowerProbQueueFunc3` exponent `n` or switch to `RiskAdverseQueueModel` to calibrate passive fill rates against observed live fills.
   - Start live validation with minimal lot sizes: aggressive limit/market orders and oversized passive quotes violate the replay zero-market-impact assumption.

## Source Files
- [examples/example.py](file:///Users/enjo/Downloads/hftbacktest-master/examples/example.py)
- [hftbacktest/examples/algo.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/algo.rs)
- [hftbacktest/examples/gridtrading_backtest.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/gridtrading_backtest.rs)
- [hftbacktest/examples/gridtrading_live.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/gridtrading_live.rs)
- [hftbacktest/examples/gridtrading_backtest_args.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/gridtrading_backtest_args.rs)
- [hftbacktest/examples/5_backtest.py](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/5_backtest.py)
- [hftbacktest/examples/6_gridsearch.py](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples/6_gridsearch.py)
- [docs/debugging_backtesting_and_live_discrepancies.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/debugging_backtesting_and_live_discrepancies.rst)

## Related Pages
- [[Latency, Asset, and Fee Models]] — `IntpOrderLatency` and `FeedLatencyAdjustment`
- [[Live Trading and Connector Crate]] — Deploying the same `algo.rs` against `LiveBot`
- [[Data Collector Crate]] — Capturing local live feeds for aligned backtesting
