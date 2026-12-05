---
title: Event Model and Bitflags
type: architecture
tags:
  - hftbacktest
  - types
  - events
  - orders
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/types.rs
  - py-hftbacktest/hftbacktest/types.py
  - py-hftbacktest/hftbacktest/order.py
---

# Event Model and Bitflags

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Market Depth Engines]], [[Data Pipeline and Validation]]

Every market tick in `hftbacktest` is represented by a flat, C-layout, cache-line-aligned `Event` struct (64 bytes), enabling zero-copy sharing across NumPy structured arrays, `.npy`/`.npz` files, Rust `Data<Event>`, and Numba `carray` views.

## The `Event` Struct

Defined in `hftbacktest/src/types.rs` (`#[repr(C, align(64))]`, `#[derive(NpyDTyped, Decode, Encode)]`, `unsafe impl POD for Event {}`) and mirrored by `event_dtype` in `py-hftbacktest/hftbacktest/types.py`:

| Field | Rust Type | NumPy Dtype | Meaning |
| :--- | :--- | :--- | :--- |
| `ev` | `u64` | `u8` (`<u8`) | Bitmask combining event kind (`0..255`), timeline flags (`EXCH_EVENT`, `LOCAL_EVENT`), and side (`BUY_EVENT`, `SELL_EVENT`), plus optional custom flags in middle bits |
| `exch_ts` | `i64` | `i8` (`<i8`) | Exchange timestamp (nanoseconds recommended) |
| `local_ts` | `i64` | `i8` (`<i8`) | Local receipt timestamp (nanoseconds recommended) |
| `px` | `f64` | `f8` (`<f8`) | Event price |
| `qty` | `f64` | `f8` (`<f8`) | Event quantity |
| `order_id` | `u64` | `u8` (`<u8`) | Order ID (used by Level-3 Market-By-Order feeds; `0` for L2) |
| `ival` | `i64` | `i8` (`<i8`) | Reserved `i64` payload (e.g., DataBento `flags` or custom data) |
| `fval` | `f64` | `f8` (`<f8`) | Reserved `f64` payload (e.g., funding rate or custom indicator) |

Total size: `8 * 8 = 64` bytes — exactly one cache line (`CACHE_LINE_SIZE = 64`).

## Event Bitmask Layout & `Event::is()`

The `ev: u64` field packs three orthogonal parts:

- **Timeline flags (high bits)**:
  - `EXCH_EVENT = 1 << 31` — Valid for processing by the Exchange processor at `exch_ts`.
  - `LOCAL_EVENT = 1 << 30` — Valid for processing by the Local processor at `local_ts`.
- **Side flags (high bits)**:
  - `BUY_EVENT = 1 << 29` — Bid side in depth events; buyer-initiated in trade events.
  - `SELL_EVENT = 1 << 28` — Ask side in depth events; seller-initiated in trade events.
- **Event kind (lowest byte `ev & 0xff`)**:
  - `DEPTH_EVENT = 1` — Incremental L2 depth update (`qty == 0` deletes level).
  - `TRADE_EVENT = 2` — Market trade.
  - `DEPTH_CLEAR_EVENT = 3` — Clear depth (either full side/book or up to `px`).
  - `DEPTH_SNAPSHOT_EVENT = 4` — Order book snapshot level.
  - `DEPTH_BBO_EVENT = 5` — Best Bid/Offer update (used in live/fusion streams).
  - `ADD_ORDER_EVENT = 10` — L3 add order.
  - `CANCEL_ORDER_EVENT = 11` — L3 delete/cancel order.
  - `MODIFY_ORDER_EVENT = 12` — L3 modify order.
  - `FILL_EVENT = 13` — L3 fill event.
  - Custom user event IDs (e.g., `100` index, `101` mark price, `102` funding rate, `103`/`104` bookTicker in `binancefutures.py`) can sit in unused values/bits.

### How `Event::is(event)` Evaluates

```rust
pub fn is(&self, event: u64) -> bool {
    if (self.ev & event) != event {
        false
    } else {
        let event_kind = event & 0xff;
        if event_kind == 0 {
            true
        } else {
            self.ev & 0xff == event_kind
        }
    }
}
```

Because `event_kind` is compared via exact equality (`self.ev & 0xff == event_kind`) rather than bitwise overlap, `DEPTH_CLEAR_EVENT (3)` does **not** falsely match `DEPTH_EVENT (1)` or `TRADE_EVENT (2)` even though `3 & 1 == 1` and `3 & 2 == 2`. Meanwhile, testing flag-only masks like `event.is(LOCAL_EVENT)` or `event.is(BUY_EVENT)` works whenever `event & 0xff == 0`.

For convenience, `types.rs` predefines composite constants like `LOCAL_BID_DEPTH_EVENT`, `EXCH_BUY_TRADE_EVENT`, `LOCAL_BID_ADD_ORDER_EVENT`, `EXCH_FILL_EVENT`, etc.

## The `Order` Struct and Lifecycle Enums

`Order` (`#[repr(C)]` in `hftbacktest/src/types.rs`, mirrored by `order_dtype` in `py-hftbacktest/hftbacktest/types.py`) represents an active or historical bot order:

- **Quantities & Prices**: `qty`, `leaves_qty`, `exec_qty`, `price_tick: i64`, `exec_price_tick: i64`, `tick_size: f64` (`price() = price_tick as f64 * tick_size`).
- **Timestamps & IDs**: `order_id: u64` (`OrderId`), `exch_timestamp: i64`, `local_timestamp: i64`.
- **Queue / Execution Metadata**: `q: Box<dyn AnyClone + Send>` (holds queue state during backtesting—`f64` for `RiskAdverseQueueModel`, `QueuePos` for `ProbQueueModel`, `L3OrderSource` for `L3FIFOQueueModel`—and `()` in live trading / bincode serialization; represented by two `u64` fields `_q1`, `_q2` in Python `order_dtype`), plus `maker: bool`.
- **Enums**:
  - `Side` (`#[repr(i8)]`): `Buy = 1`, `Sell = -1`, `None = 0`, `Unsupported = 127`.
  - `Status` (`#[repr(u8)]`): `None = 0`, `New = 1`, `Expired = 2`, `Filled = 3`, `Canceled = 4`, `PartiallyFilled = 5`, `Rejected = 6`, `Replaced = 7`, `Unsupported = 255`.
  - `TimeInForce` (`#[repr(u8)]`): `GTC = 0`, `GTX = 1` (Post-only), `FOK = 2`, `IOC = 3`, `Unsupported = 255`.
  - `OrdType` (`#[repr(u8)]`): `Limit = 0`, `Market = 1`, `Unsupported = 255`.

### Order State Helpers
- `order.active()` — `status == Status::New || status == Status::PartiallyFilled`.
- `order.pending()` — `req != Status::None`.
- `order.cancellable()` — `(status == Status::New || status == Status::PartiallyFilled) && req == Status::None`.
- `order.update(&resp)` — Updates fields from a response while warning if `resp.exch_timestamp < self.exch_timestamp`.

## `StateValues` and `ElapseResult`

`StateValues` (`#[repr(C)]`, `state_values_dtype` in Python) stores per-asset state:
- `position: f64` (updated in both backtest and live; in live trading, `LiveBot` docs explicitly warn that currently only `position` is delivered validly while `balance`, `fee`, `num_trades`, `trading_volume`, `trading_value` are backtest-only).

`ElapseResult` communicates why an advancing method returned:
- `Ok` (`0` in Python FFI) — Reached requested elapsed duration (or request submitted when `wait=False`).
- `EndOfData` (`1` in Python FFI) — Data stream exhausted (or IPC interrupted in live).
- `MarketFeed` (`2` in Python FFI) — Returned early from `wait_next_feed` on market feed event.
- `OrderResponse` (`3` in Python FFI) — Returned early on order response.

## Source Files
- [types.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/types.rs)
- [py-hftbacktest/hftbacktest/types.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/types.py)
- [py-hftbacktest/hftbacktest/order.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/order.py)

## Related Pages
- [[Core Engine and Derive Crates]] — `#[derive(NpyDTyped)]` schema generation for `Event`
- [[Exchange and Queue Fill Models]] — How `Order` status and `q` queue state evolve
- [[Python Bindings and Numba FFI]] — Zero-copy `carray` views of `event_dtype`, `order_dtype`, and `state_values_dtype`
- [[Glossary and Roadmap]] — Live vs backtest `StateValues` caveats
