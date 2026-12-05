---
title: Dual-Timeline Simulation Engine
type: architecture
tags:
  - hftbacktest
  - architecture
  - backtest
  - simulation
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/backtest/mod.rs
  - hftbacktest/src/backtest/evs.rs
  - hftbacktest/src/backtest/order.rs
  - hftbacktest/src/backtest/proc/mod.rs
  - hftbacktest/src/backtest/proc/local.rs
  - hftbacktest/src/types.rs
---

# Dual-Timeline Simulation Engine

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Event Model and Bitflags]], [[Market Depth Engines]], [[Exchange and Queue Fill Models]], [[Latency, Asset, and Fee Models]]

`hftbacktest` simulates each asset through **two decoupled processors** running on separate timelines over the same chronological event stream: a **Local Processor** (the trading bot's view at `local_ts`) and an **Exchange Processor** (the matching engine's view at `exch_ts`), connected by a latency-aware bidirectional [[Latency, Asset, and Fee Models|OrderBus]].

## Why Two Timelines?

In live trading:
1. An exchange matching event occurs at `exch_ts` and arrives at the strategy host later at `local_ts` (**feed latency**).
2. An order request sent by the strategy at `cur_ts` reaches the matching engine at `cur_ts + entry_latency` (**order entry latency**).
3. The exchange's acknowledgement or fill returns to the strategy at `exch_ts + response_latency` (**order response latency**).

Because an exchange event (`EXCH_EVENT`) and a local receipt (`LOCAL_EVENT`) can interleave across multiple assets and order messages, the simulator schedules **4 distinct event streams per asset** inside `EventSet` (`hftbacktest/src/backtest/evs.rs`).

## `EventSet` Scheduler

`EventSet` maintains a 64-byte cache-line-aligned array (`AlignedArray<i64, CACHE_LINE_SIZE>`) of length `4 * num_assets`, initialized to `i64::MAX`:

| Slot Offset (`4 * asset_no + k`) | `EventIntentKind` | Source | Meaning |
| :--- | :--- | :--- | :--- |
| `+ 0` | `LocalData = 0` | `local[asset_no].advance()` | Next feed event with `LOCAL_EVENT` flag at `ev.local_ts` |
| `+ 1` | `LocalOrder = 1` | `local.earliest_recv_order_timestamp()` | Earliest order response arriving at local from `to_local` bus |
| `+ 2` | `ExchData = 2` | `exch[asset_no].advance()` | Next feed event with `EXCH_EVENT` flag at `ev.exch_ts` |
| `+ 3` | `ExchOrder = 3` | `local.earliest_send_order_timestamp()` | Earliest order request arriving at exchange from `to_exch` bus |

`EventSet::next()` scans all `4 * num_assets` slots for the minimum timestamp (returning `None` if all are `i64::MAX`) and decodes `(evst_no >> 2, evst_no & 3)` into `EventIntent { timestamp, asset_no, kind }`.

> [!NOTE] Lazy Event Filtering
> `BacktestProcessorState::advance()` scans `self.data[rn]` using `processor.event_seen_timestamp(&event)`. `Local`/`L3Local` return `Some(ev.local_ts)` only if `ev.is(LOCAL_EVENT)`; exchange processors return `Some(ev.exch_ts)` only if `ev.is(EXCH_EVENT)`. Events lacking the corresponding flag are skipped on that processor side without interrupting the other timeline. See [[Event Model and Bitflags]] and [[Data Pipeline and Validation]].

## Simulation Step Loop (`Backtest::goto`)

```mermaid
sequenceDiagram
    participant Algo as Strategy (Bot<MD>)
    participant Evs as EventSet
    participant Local as Local / L3Local
    participant Bus as OrderBus (to_exch / to_local)
    participant Exch as Exchange Processor

    Algo->>Evs: elapse(duration) / wait_next_feed / wait_order_response
    Note over Evs: First call initializes cur_ts to earliest EventSet timestamp
    loop While next Evs timestamp <= target timestamp
        alt EventIntentKind::LocalData
            Evs->>Local: process(&local.data[row]) at local_ts
            Evs->>Local: advance() -> update_local_data
        else EventIntentKind::ExchData
            Evs->>Exch: process(&exch.data[row]) at exch_ts
            Exch-->>Bus: respond(filled_order) if passive fill triggered
            Evs->>Exch: advance() -> update_exch_data & update_local_order
        else EventIntentKind::ExchOrder
            Evs->>Exch: process_recv_order(ev.timestamp)
            Exch->>Bus: receive(ts) -> ack_new / ack_cancel / ack_modify
            Exch->>Bus: respond(order) -> to_local at exch_ts + response_latency
            Evs->>Evs: update_exch_order & update_local_order
        else EventIntentKind::LocalOrder
            Evs->>Local: process_recv_order(ev.timestamp, wait_order_resp_id)
            Local->>Bus: receive(ts) -> apply_fill if Status::Filled, update local orders
            Note over Evs: If matched wait_order_response, shorten target timestamp = ev.timestamp
        end
    end
    Evs-->>Algo: cur_ts = timestamp; return ElapseResult
```

## Bidirectional `OrderBus` Mechanics

Defined in `hftbacktest/src/backtest/order.rs`, `order_bus(latency_model)` creates a paired `(ExchToLocal<LM>, LocalToExch<LM>)` sharing two `Rc<UnsafeCell<VecDeque<(Order, i64)>>>` queues (`to_exch` and `to_local`).

Key invariants:
- **Monotonic enforcement**: `OrderBus::append` sets `timestamp = timestamp.max(latest_timestamp)` so responses/requests never overtake earlier ones in the queue.
- **Pre-engine rejection**: In `LocalToExch::request`, if `order_latency.entry(local_ts, &order) < 0`, the request is rejected before reaching the matching engine (`reject(&mut order)` sets `order.req = Status::Rejected` and restores original price/qty on modify), and the rejection is pushed directly to `to_local` at `order.local_timestamp - order_entry_latency`. See [[Latency, Asset, and Fee Models]].
- **Partial fill response delivery**: In `PartialFillExchange::fill`, `Status::PartiallyFilled` or `Status::Filled` on a maker fill invokes `order_e2l.respond(order.clone())`. In `Local::process_recv_order_`, notice `if order.status == Status::Filled { self.state.apply_fill(&order); }` — see `Local` (`hftbacktest/src/backtest/proc/local.rs:102`) for how local `State` tracks fills.

## Unified `Bot<MD>` Interface

Both `Backtest<MD>` and `LiveBot<CH, MD>` implement `Bot<MD>` (`hftbacktest/src/types.rs`), enabling identical strategy code across backtesting and live execution:

| Method | Backtest Behavior | Live Behavior (`LiveBot`) |
| :--- | :--- | :--- |
| `current_timestamp()` | `self.cur_ts` (nanoseconds from data; initialized from `i64::MAX` on first `elapse` / `wait_next_feed` / `goto_end`) | `Utc::now().timestamp_nanos_opt()` |
| `elapse(duration)` | Runs `goto::<false>(cur_ts + duration, None)` | Polls IPC channel until `duration` elapsed (respecting `BatchStart`/`BatchEnd`) |
| `elapse_bt(duration)` | Calls `self.elapse(duration)` (models compute/think time) | No-op returning `Ok(ElapseResult::Ok)` |
| `wait_next_feed(include_order_resp, timeout)` | Runs `goto::<true>(...)`; returns `MarketFeed` or `OrderResponse` on earliest feed/response | Returns `MarketFeed` / `OrderResponse` immediately on IPC receipt (outside batch mode) |
| `wait_order_response(asset_no, order_id, timeout)` | Runs `goto::<false>(cur_ts + timeout, Specified { asset_no, order_id })` | Waits for matching `LiveEvent::Order` up to `timeout` |
| `submit_buy_order` / `submit_sell_order` / `submit_order` | Queues on `LocalToExch`; if `wait`, blocks until `UNTIL_END_OF_DATA` for response | Sends `LiveRequest::Order`; if `wait`, waits up to 60s (`60_000_000_000` ns) |
| `modify(asset_no, order_id, price, qty, wait)` | Queues `Status::Replaced` request | Currently `todo!()` in `LiveBot` |
| `cancel(asset_no, order_id, wait)` | Queues `Status::Canceled` request (requires `order.req == Status::None`) | Sends `LiveRequest::Order` with `Status::Canceled` (requires `order.cancellable()`) |
| `clear_inactive_orders(asset_no)` | Retains orders not `Expired`/`Filled`/`Canceled` | Retains `order.active()` (`New` or `PartiallyFilled`) |
| `feed_latency(asset_no)` / `order_latency(asset_no)` | Last `(exch_ts, local_ts)` / `(req_ts, exch_ts, resp_ts)` | Same from live events |

## `Asset` Builders & Multi-Asset Support

`BacktestBuilder<MD>` adds multiple `Asset<dyn LocalProcessor<MD>, dyn Processor, Event>` instances via `L2AssetBuilder` or `L3AssetBuilder`. Each asset can independently configure its `data`, `latency_model`, `asset_type`, `fee_model`, `exchange` (`NoPartialFillExchange` / `PartialFillExchange`), `queue_model`, `depth`, `parallel_load`, `latency_offset`, and `last_trades_capacity`. Note that `L3AssetBuilder` currently supports `NoPartialFillExchange` (mapped to `L3NoPartialFillExchange`) and marks `PartialFillExchange` as `unimplemented!()`.

For custom event-driven callbacks in Rust, wrap `Local` in a custom struct implementing `LocalProcessor<MD>` and `Processor` (see `hftbacktest/examples/custom_evhandling.rs`) and pass it to `Backtest::new`.

## Source Files
- [backtest/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/mod.rs)
- [backtest/evs.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/evs.rs)
- [backtest/order.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/order.rs)
- [backtest/proc/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/proc/mod.rs)
- [backtest/proc/local.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/proc/local.rs)
- [types.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/types.rs)

## Related Pages
- [[Core Engine and Derive Crates]] — `Reader`, `Cache`, and `build_asset!` wiring
- [[Live Trading and Connector Crate]] — `LiveBot<CH, MD>` implementation of `Bot<MD>`
- [[Python Bindings and Numba FFI]] — C-ABI wrappers exposing `Backtest` to `@njit`
