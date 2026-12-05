---
title: Live Trading and Connector Crate
type: crate
tags:
  - hftbacktest
  - live
  - connector
  - ipc
  - iceoryx2
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/live/mod.rs
  - hftbacktest/src/live/bot.rs
  - hftbacktest/src/live/recorder.rs
  - hftbacktest/src/live/ipc/mod.rs
  - hftbacktest/src/live/ipc/config.rs
  - hftbacktest/src/live/ipc/iceoryx.rs
  - connector/Cargo.toml
  - connector/README.md
  - connector/src/main.rs
  - connector/src/connector.rs
  - connector/src/utils.rs
  - connector/src/binancefutures/mod.rs
  - connector/src/binancefutures/ordermanager.rs
  - connector/src/binancespot/mod.rs
  - connector/src/bybit/mod.rs
  - connector/src/bybit/ordermanager.rs
---

# Live Trading and Connector Crate

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Market Depth Engines]], [[Glossary and Roadmap]]

Live trading in `hftbacktest` uses a **decoupled multi-process architecture**: one or more `connector` processes manage exchange WebSocket/REST connections and feed fusion, while one or more strategy bots (`LiveBot`) communicate with them over zero-copy shared-memory IPC (`iceoryx2`). Both `connector` and bots must run on the **same machine**.

## End-to-End IPC Topology

```mermaid
flowchart TB
    subgraph Bot1["Strategy Bot A (id = rand u64)"]
        LB1["LiveBot<IceoryxUnifiedChannel, MD>"]
    end
    subgraph Bot2["Strategy Bot B (id = rand u64)"]
        LB2["LiveBot<IceoryxUnifiedChannel, MD>"]
    end

    subgraph IPC["Iceoryx2 Shared Memory Services"]
        FROM["{name}/FromBot\n(LiveRequest + CustomHeader{id, len})"]
        TO["{name}/ToBot\n(LiveEvent + CustomHeader{id=0 or bot_id, len})"]
    end

    subgraph CONN["connector Process (--name <name>)"]
        RX["run_receive_task\n(polls 1000ns, dispatches to Connector)"]
        CIMPL["BinanceFutures / BinanceSpot / Bybit\n(WS market/user/trade + REST + OrderManager)"]
        PUB["run_publish_task\n(FusedHashMapMarketDepth + Position + Snapshots)"]
        RX --> CIMPL --> PUB
    end

    LB1 -->|RegisterInstrument / Order| FROM
    LB2 -->|RegisterInstrument / Order| FROM
    FROM --> RX
    PUB -->|Feed / Order / Position / Error / Batch| TO
    TO --> LB1
    TO --> LB2
```

## IPC Protocol (`hftbacktest/src/live/ipc/`)

- **Service Naming**: For a connector named `{name}`, two Iceoryx2 pub/sub byte-slice services (`[u8]` with `CustomHeader { id: u64, len: usize }`) are created:
  - `{name}/FromBot`: `max_publishers = config.max_bots`, `max_subscribers = 1`. Carries `bincode::encode`d `LiveRequest`.
  - `{name}/ToBot`: `max_publishers = 1`, `max_subscribers = config.max_bots`. Carries `bincode::encode`d `LiveEvent`.
- **Sizing & Config** (`config.rs`):
  - `MAX_PAYLOAD_SIZE = 512` bytes per sample.
  - Defaults: `buffer_size = 10000`, `max_bots = 200`. Overridable by setting `HFTBACKTEST_CHANNEL_CONFIG` env var to a TOML file with `buffer_size` and `max_bots`.
- **Message Routing (`id`)**:
  - Each `LiveBot` gets a random `u64` `id` (or explicit `.id(...)`).
  - Broadcast events (market depth, trades) are sent with `id = TO_ALL (0)`.
  - Bot-targeted messages (initial `RegisterInstrument` snapshot batch, order updates, targeted errors) carry the target bot's `id`, and `IceoryxUnifiedChannel::recv_timeout` discards samples where `dst_id != 0 && dst_id != self.id`.
- **Batch Mode**: `LiveEvent::BatchStart` and `LiveEvent::BatchEnd` bracket multi-event bursts (such as initial instrument registration snapshots or multi-level depth updates). `LiveBot::elapse_` keeps draining inside a batch without timing out or prematurely returning `MarketFeed` / `OrderResponse`.

## `LiveBot<CH, MD>` (`hftbacktest/src/live/bot.rs`)

- **Setup**: `LiveBotBuilder::new()` registers `Instrument::new(connector_name, symbol, tick_size, lot_size, depth, last_trades_cap)`, optional `.error_handler(...)` (for `ErrorKind::{ConnectionInterrupted, CriticalConnectionError, OrderError, Custom}`), and optional `.order_recv_hook(|prev, new| ...)` (useful for live latency logging—see `hftbacktest/examples/logging_order_latency.rs`).
- **Registration**: On `.build()`, sends `LiveRequest::RegisterInstrument { symbol, tick_size, lot_size }` to each connector. The connector responds with a `BatchStart -> existing orders -> position -> FusedHashMapMarketDepth snapshot -> BatchEnd` sequence.
- **State Caveats**:
  - Only `state_values.position` is updated in live mode (`LiveEvent::Position`); `balance`, `fee`, `num_trades`, `trading_volume`, `trading_value` remain unused in `LiveBot`.
  - `Bot::modify` is currently `todo!()` in `LiveBot`.
  - `submit(..., wait=true)` and `cancel(..., wait=true)` hardcode a 60-second timeout (`60_000_000_000` ns).
- **`LoggingRecorder`** (`hftbacktest/src/live/recorder.rs`): Logs `tracing::info!` whenever an asset's mid price or `StateValues` changes.

## `connector` Crate (`connector/`)

### CLI & Core Architecture
```bash
connector <NAME> <CONNECTOR_TYPE> <CONFIG_TOML>
```
1. **Receive Thread** (`run_receive_task`): Polls `IceoryxBuilder::new(name).bot(false).receiver()` every `1000` ns and dispatches `RegisterInstrument`, `Status::New` -> `connector.submit()`, and `Status::Canceled` -> `connector.cancel()`.
2. **Publish Task** (`run_publish_task`): Receives `PublishEvent` on a Tokio unbounded channel, maintains per-symbol `FusedHashMapMarketDepth` and `Position`, deduplicates/fuses multi-stream updates via `handle_ev`, and publishes `LiveEvent` to `{name}/ToBot`.

### Supported Connectors

| Connector | Feature Flag | Market Data | Order Execution & Private Stream | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `binancefutures` | `binancefutures` | WS `depth` + `trade` + REST initial depth snapshot | **REST API** (`HMAC-SHA256`) + WS User Data Stream (`listenKey`) | Lowercase symbols required; currently natural-refresh depth only; dual WS+REST `OrderManager` reconciliation |
| `binancespot` | `binancespot` | WS streams + REST | **REST API** (`Ed25519` PEM signing!) + WS API User Data Stream (`ws_api_url`) | Uses `sign_ed25519` (unlike Futures' `sign_hmac_sha256`); note minor copy-paste log text in `register` |
| `bybit` | `bybit` | WS public stream (`orderbook.1`, `orderbook.*`, `publicTrade`) | **WS Trade Stream** (`trade_url`, `order.create` / `order.cancel`) + WS Private Stream | `order_prefix` cannot contain `'/'` and max len 8; `TimeInForce::GTX` maps to `"PostOnly"` |

### Dual-Channel Order Reconciliation (`binancefutures/ordermanager.rs`)
Because Binance Futures delivers order updates over **both** REST responses and the User Data WebSocket in arbitrary arrival order, `OrderManager` tracks `OrderExt { symbol, order, removed_by_ws, removed_by_rest }`:
- Generates unique `client_order_id = "{prefix}{rand_16}"`.
- Notifies the bot immediately on the first terminal event (`Canceled`/`Filled`/`Expired`), removing the `(symbol, order_id) -> client_order_id` mapping so the bot can reuse `order_id`.
- Retains the `orders` entry by `client_order_id` until **both** `removed_by_ws` and `removed_by_rest` are confirmed, preventing late out-of-order messages from creating ghost orders.

### Shared Utilities (`connector/src/utils.rs`)
- `ExponentialBackoff` (`min_delay = 100ms`, `factor = 2`, `max_delay = 60s`, `reset_interval = 300s`) + `Retry` wrapper used across all connector WS streams.
- `SymbolOrderId` + zero-allocation lookup `RefSymbolOrderId` via `hashbrown::Equivalent`.

## Source Files
- [hftbacktest/src/live/bot.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/live/bot.rs)
- [hftbacktest/src/live/ipc/iceoryx.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/live/ipc/iceoryx.rs)
- [hftbacktest/src/live/ipc/config.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/live/ipc/config.rs)
- [connector/src/main.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/main.rs)
- [connector/src/connector.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/connector.rs)
- [connector/src/binancefutures/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/binancefutures/mod.rs)
- [connector/src/binancefutures/ordermanager.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/binancefutures/ordermanager.rs)
- [connector/src/binancespot/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/binancespot/mod.rs)
- [connector/src/bybit/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/connector/src/bybit/mod.rs)

## Related Pages
- [[Event Model and Bitflags]] — `LiveEvent`, `LiveRequest`, `LiveError`, and `Order`
- [[Python Bindings and Numba FFI]] — Conditional `live` bindings in `py-hftbacktest`
- [[Strategy Patterns and Research Playbook]] — Live order latency logging and discrepancy debugging
