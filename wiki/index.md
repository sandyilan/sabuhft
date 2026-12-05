---
title: sabuHFT Brain Wiki
type: index
tags:
  - hftbacktest
  - moc
  - index
status: current
updated: 2026-12-04
sources:
  - Cargo.toml
  - README.rst
  - ROADMAP.md
  - docs/index.rst
---

# sabuHFT Brain Wiki

**sabuHFT** (maintaining the internal `hftbacktest` v0.9.4 Rust crate / `hftbacktest` v2.4.4 Python import module and `sabuhft` distribution package, maintained by `sabari`) is a market-replay high-frequency trading (HFT) and market-making simulation and live-execution framework. It focuses on **accurate replay fidelity**—explicitly modeling feed latency, order entry/response latency, and order queue position across Level-2 (Market-By-Price) and Level-3 (Market-By-Order) feeds—while allowing the same strategy logic (in Rust via the `Bot<MD>` trait) to run in both backtesting and live trading.

> [!NOTE] Core Philosophy
> Accurate backtesting should be neither artificially pessimistic (hiding real microstructure edge) nor unrealistically optimistic (ignoring queue position and latencies). Validate backtest execution against live trading first before parameter optimization. See [[Strategy Patterns and Research Playbook]].

## Workspace Map

The workspace (`Cargo.toml`, edition 2024, MSRV 1.91.1) comprises five Rust crates plus Python bindings, examples, and Sphinx documentation:

| Component | Path | Purpose | Wiki Page |
| :--- | :--- | :--- | :--- |
| Core Engine | [hftbacktest/](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest) | Dual-timeline replay simulator, depth engines, queue/latency/fee models, `LiveBot`, Iceoryx2 IPC | [[Core Engine and Derive Crates]] |
| Proc Macros | [hftbacktest-derive/](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest-derive) | `#[derive(NpyDTyped)]` and `build_asset!` combinatorial asset builder macro | [[Core Engine and Derive Crates]] |
| Python + Numba | [py-hftbacktest/](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest) | PyO3 + `ctypes` + Numba `@jitclass`/`@intrinsic` bridge, `data` converters, `stats` reporting | [[Python Bindings and Numba FFI]] |
| Feed Collector | [collector/](file:///Users/enjo/Downloads/hftbacktest-master/collector) | Standalone async WebSocket logger writing daily `.gz` raw tick files | [[Data Collector Crate]] |
| Live Connector | [connector/](file:///Users/enjo/Downloads/hftbacktest-master/connector) | Standalone multi-bot exchange gateway over shared-memory Iceoryx2 IPC | [[Live Trading and Connector Crate]] |
| Strategy Examples | [examples/](file:///Users/enjo/Downloads/hftbacktest-master/examples), [hftbacktest/examples/](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/examples) | 22+ Jupyter tutorials, Rust grid-trading backtest/live bots, parallel sweep scripts | [[Strategy Patterns and Research Playbook]] |

## System Architecture Graph

```mermaid
flowchart LR
    subgraph Offline["Offline Data & Research Pipeline"]
        COL["collector crate\n(WS -> .gz raw logs)"] --> CONV["py-hftbacktest data utils\n(convert + validate + fuse)"]
        VEND["Tardis / Databento /\nExchange Hist"] --> CONV
        CONV -->|".npz / .npy\n64B-aligned Event[]"| READER["Reader + Cache\n(parallel loader / S3)"]
    end

    subgraph Core["Core Simulation & Bot Interface (hftbacktest)"]
        READER --> BT["Backtest<MD>\n(Local <-> OrderBus <-> Exch)"]
        BT --> BOT["Bot<MD> Trait\n(Unified Algo API)"]
        LIVE["LiveBot<CH, MD>\n(IceoryxUnifiedChannel)"] --> BOT
        PY["py-hftbacktest\n(PyO3 + ctypes + Numba @njit)"] -.-> BT
        PY -.-> LIVE
    end

    subgraph Online["Live Trading Infrastructure"]
        EXCH["Exchanges\n(Binance Futures/Spot, Bybit)"] <--> CONN["connector crate\n(FusedDepth + OrderManager)"]
        CONN <-->|"Iceoryx2 IPC\n{name}/ToBot & FromBot"| LIVE
    end
```

## Wiki Navigation (Maps of Content)

### 1. Core Simulation Architecture
- [[Dual-Timeline Simulation Engine]] — `EventSet`, `LocalProcessor` vs exchange `Processor`, `OrderBus`, `Backtest<MD>` stepping (`elapse`, `wait_next_feed`, `wait_order_response`), and unified `Bot<MD>` contract.
- [[Event Model and Bitflags]] — 64-byte aligned `Event`, bitmask semantics (`Event::is`), `Order`, `Side`, `Status`, `TimeInForce`, `OrdType`, and `StateValues`.
- [[Market Depth Engines]] — `HashMapMarketDepth`, `ROIVectorMarketDepth`, `BTreeMarketDepth`, `FusedHashMapMarketDepth`, natural refresh, and L3 order-book tracking.

### 2. Microstructure & Accounting Models
- [[Exchange and Queue Fill Models]] — `NoPartialFillExchange`, `PartialFillExchange`, `L3NoPartialFillExchange`, `RiskAdverseQueueModel`, `ProbQueueModel` (5 probability functions), and `L3FIFOQueueModel`.
- [[Latency, Asset, and Fee Models]] — `ConstantLatency`, `IntpOrderLatency` (and negative rejection convention), `FeedLatencyAdjustment`, `LinearAsset` vs `InverseAsset`, and `TradingValueFeeModel` / `TradingQtyFeeModel` / `FlatPerTradeFeeModel`.

### 3. Crates & Subsystems
- [[Core Engine and Derive Crates]] — `hftbacktest` crate layout, feature flags (`backtest`, `live`, `s3`), `AlignedArray`, `Data`/`Reader`/`Cache`, `BacktestRecorder`, and `hftbacktest-derive`.
- [[Data Collector Crate]] — `collector` CLI, exchange stream subscriptions, daily `RotatingFile` `.gz` writer, Binance gap recovery + `Throttler`.
- [[Live Trading and Connector Crate]] — `LiveBot`, `IceoryxUnifiedChannel` IPC protocol, `connector` traits, `FusedHashMapMarketDepth` feed fusion, and dual-channel `OrderManager`.
- [[Python Bindings and Numba FFI]] — How `py-hftbacktest` achieves zero-interpreter-overhead backtesting via PyO3 + `CDLL` + `@jitclass` + `@intrinsic`, plus `Recorder` and Polars `stats` metrics.

### 4. Data, Strategies, & Reference
- [[Data Pipeline and Validation]] — `.npy`/`.npz` binary invariants, timestamp ordering (`correct_local_timestamp`, `correct_event_order`, `validate_event_order`), `FuseMarketDepth`, snapshots, synthetic latency, and all 10+ converter modules.
- [[Strategy Patterns and Research Playbook]] — Idiomatic `@njit` and Rust bot loops, v1-to-v2 migration pitfalls, GLFT & alpha market-making models, parallel Rust sweeps, and debugging backtest-vs-live divergence.
- [[Glossary and Roadmap]] — Canonical terminology, `ROADMAP.md` tracker, and verified implementation gaps/TODOs in the codebase.

## Quick Reading Paths

- **New to the codebase?** Start with [[Dual-Timeline Simulation Engine]] -> [[Event Model and Bitflags]] -> [[Exchange and Queue Fill Models]].
- **Preparing market data?** Read [[Data Collector Crate]] -> [[Data Pipeline and Validation]] -> [[Market Depth Engines]].
- **Writing strategies in Python/Numba?** Read [[Python Bindings and Numba FFI]] -> [[Strategy Patterns and Research Playbook]].
- **Deploying live in Rust?** Read [[Live Trading and Connector Crate]] -> [[Strategy Patterns and Research Playbook]].
