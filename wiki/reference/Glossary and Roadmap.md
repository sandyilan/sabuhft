---
title: Glossary and Roadmap
type: reference
tags:
  - hftbacktest
  - glossary
  - roadmap
  - reference
status: current
updated: 2026-12-04
sources:
  - ROADMAP.md
  - docs/market_maker_program.rst
  - hftbacktest/src/types.rs
  - hftbacktest/src/backtest/mod.rs
  - hftbacktest/src/live/bot.rs
  - py-hftbacktest/src/lib.rs
---

# Glossary and Roadmap

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Live Trading and Connector Crate]], [[Python Bindings and Numba FFI]]

## Domain & Codebase Glossary

- **AOS vs SOA**: Array of Structures (`Event` structured array in v2) vs Structure of Arrays (deprecated v1 format).
- **`Bot<MD>`**: Core unified trait implemented by both `Backtest<MD>` and `LiveBot<CH, MD>`.
- **`EXCH_EVENT` / `LOCAL_EVENT`**: Bitflags in `Event.ev` gating whether an event row is processed on the exchange timeline (`exch_ts`) or local timeline (`local_ts`).
- **Feed Fusion**: Merging high-frequency L1 BBO (`DEPTH_BBO_EVENT`) and slower/deeper L2 depth feeds (`DEPTH_EVENT`) while rejecting stale ticks via `FusedHashMapMarketDepth`.
- **Feed Latency**: `local_ts - exch_ts` (network + parsing delay from exchange matching engine to strategy host).
- **`GTX`**: Good 'Til Crossing (Post-Only) `TimeInForce` — expires/rejects immediately if it would take liquidity.
- **L2 (Market-By-Price)** vs **L3 (Market-By-Order)**: Aggregated quantity per price tick vs individual `order_id`-tracked orders in FIFO queues (`L3FIFOQueueModel`).
- **Natural Refresh**: Automatically advancing/retracting `best_bid_tick` or `best_ask_tick` in `HashMapMarketDepth` and `ROIVectorMarketDepth` when an update crosses the opposite side, recovering from dropped depth packets.
- **`OrderBus` (`ExchToLocal` / `LocalToExch`)**: Paired latency-enforcing `VecDeque` channels transporting `Order` requests and responses between `Local` and `Exchange` processors.
- **ROI (Range of Interest)**: Fixed `[roi_lb, roi_ub]` price bounds used by `ROIVectorMarketDepth` to store depth levels in contiguous `Vec<f64>` slices.
- **Tick / Lot Quantization**: Converting floating prices/quantities via `(px / tick_size).round() as i64` and `(qty / lot_size).round() as i64` (`INVALID_MIN = i64::MIN`, `INVALID_MAX = i64::MAX`).

## Project Roadmap Status (`ROADMAP.md`)

### Completed Milestones (`[X]`)
- **Python**: Rust backend (`py-hftbacktest`), Polars-based performance reporting (`hftbacktest.stats`).
- **Rust Backtesting**: Level-3 MBO backtesting (`L3Local`, `L3NoPartialFillExchange`, `L3FIFOQueueModel`), Data Fusion (`FusedHashMapMarketDepth` / `FuseMarketDepth`), cross-region latency offset (`FeedLatencyAdjustment`, `OrderLatencyAdjustment`), `ROIVectorMarketDepth`, fee models (`TradingValueFeeModel`, `TradingQtyFeeModel`, `FlatPerTradeFeeModel`, `DirectionalFees`), parallel data loading (`Reader`), and order modification (`Bot::modify`).
- **Rust Live & Connector**: Shared-memory external `connector` via `iceoryx2`, Bybit MVP connector (alongside `binancefutures` and `binancespot`).
- **Examples**: ARMA/ARIMA/GARCH underlying MM, statistical arbitrage/optimal execution alpha MM, large-tick queue MM, v2.0.0 migration across tutorials.

### Planned / Open Items (`[ ]`)
- **Python**: Additional reporting metrics/charts; Python live trading support (currently Rust-only for production, though `py-hftbacktest` has experimental `live` feature bindings behind `#[cfg(feature = "live")]`).
- **Backtesting**: Additional queue/exchange models; granular per-operation latencies (place/modify/cancel/fill/position); Parquet file support; accelerated preprocessed data processor.
- **Live & Connectors**: Live L3 MBO; TCP remote IPC channel; Binance Futures WebSocket Order API (currently REST); Binance non-natural-refresh depth management; Binance COIN-M / Options; OKX, Hyperliquid, Coinbase, Kraken, CDC, Databento live, TradFi connectors; splitting market-data vs order-management connectors.
- **Orchestration & Infra**: Central live bot orchestration + Telegram integration; expanded CI/tests/docs.

## Verified Code-Level Limitations & TODOs
Observed directly in source during analysis:
1. **`L3PartialFillExchange`**: Marked `unimplemented!()` in `L3AssetBuilder::build` (`hftbacktest/src/backtest/mod.rs:546`) and explicitly rejected in `py-hftbacktest/src/lib.rs:520-525, 577-582`.
2. **`LiveBot::modify`**: Currently `todo!()` in `hftbacktest/src/live/bot.rs:555` (live connectors only dispatch `Status::New` and `Status::Canceled`).
3. **`LiveBot` `StateValues`**: Only `position` is updated in live mode (`hftbacktest/src/types.rs:731`, `hftbacktest/src/live/bot.rs:436-440`).
4. **`BTreeMarketDepth::snapshot()`**: Currently `todo!()`, and `ROIVectorMarketDepth::snapshot()` is `unimplemented!()`.
5. **`connector` `fuse` module**: Commented out in `connector/src/main.rs:49`; live fusion is handled inline by `FusedHashMapMarketDepth` in `run_publish_task`.

## Source Files
- [ROADMAP.md](file:///Users/enjo/Downloads/hftbacktest-master/ROADMAP.md)
- [docs/market_maker_program.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/market_maker_program.rst)
- [hftbacktest/src/types.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/types.rs)
- [hftbacktest/src/backtest/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/mod.rs)
- [hftbacktest/src/live/bot.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/live/bot.rs)

## Related Pages
- [[Market Depth Engines]] — `L3MarketDepth`, natural refresh, ROI bounds
- [[Exchange and Queue Fill Models]] — `ProbQueueModel`, `L3FIFOQueueModel`
- [[Data Pipeline and Validation]] — AOS vs SOA v2 migration
