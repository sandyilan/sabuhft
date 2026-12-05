---
title: Market Depth Engines
type: architecture
tags:
  - hftbacktest
  - orderbook
  - depth
  - l2
  - l3
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/depth/mod.rs
  - hftbacktest/src/depth/hashmapmarketdepth.rs
  - hftbacktest/src/depth/roivectormarketdepth.rs
  - hftbacktest/src/depth/btreemarketdepth.rs
  - hftbacktest/src/depth/fuse.rs
---

# Market Depth Engines

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Event Model and Bitflags]], [[Exchange and Queue Fill Models]]

`hftbacktest` separates order book query/mutation interfaces into traits (`MarketDepth`, `L2MarketDepth`, `L3MarketDepth`, `L1MarketDepth`, `ApplySnapshot`) and supplies four concrete implementations tailored to robustness, cache locality, L3 tracking, and multi-feed fusion.

All implementations quantize prices and quantities to integer ticks/lots via `(price / tick_size).round() as i64` and `(qty / lot_size).round() as i64`, using sentinel values `INVALID_MIN = i64::MIN` for empty best bid and `INVALID_MAX = i64::MAX` for empty best ask (`best_bid()` / `best_ask()` return `f64::NAN` when empty).

## Comparison of Implementations

| Implementation | Backing Store | Traits Implemented | Key Strength | Trade-offs / Caveats |
| :--- | :--- | :--- | :--- | :--- |
| `HashMapMarketDepth` | `HashMap<i64, f64>` + `HashMap<OrderId, L3Order>` | `MarketDepth`, `L2MarketDepth`, `L3MarketDepth`, `ApplySnapshot` | **Natural refresh** on crossed/missing L2 feeds; supports L2 & L3 | Scanning for new BBO iterates tick-by-tick between `best` and `low_bid_tick`/`high_ask_tick` |
| `ROIVectorMarketDepth` | Contiguous `Vec<f64>` over `[roi_lb, roi_ub]` + `HashMap<OrderId, L3Order>` | `MarketDepth`, `L2MarketDepth`, `L3MarketDepth`, `ApplySnapshot` | Fastest access (`bid_depth()`, `ask_depth()` slices) for book imbalance / OBI / pricing around mid | Events outside `[roi_lb, roi_ub]` are ignored; queries outside ROI return `f64::NAN` (`best_bid_qty` returns `0.0`); `snapshot()` is `unimplemented!()` |
| `BTreeMarketDepth` | `BTreeMap<i64, f64>` + `HashMap<OrderId, L3Order>` | `MarketDepth`, `L2MarketDepth`, `L3MarketDepth`, `ApplySnapshot` | Sorted key ordering (`keys().last()` / `keys().next()`) | **No natural refresh**: missing depth deletion causes persistent crossed book; `snapshot()` is `todo!()` |
| `FusedHashMapMarketDepth` | `HashMap<i64, QtyTimestamp>` | `MarketDepth`, `ApplySnapshot` + fusion update methods | Combines L1 BBO + multiple L2 depth streams while discarding stale updates by `exch_ts` | Synthesizes deletion events when BBO crosses or backs off; used in `connector` and `FuseMarketDepth` |

## Natural Refresh in `HashMapMarketDepth` and `ROIVectorMarketDepth`

In real-world crypto WebSocket feeds, occasional missed depth updates or snapshot boundaries can leave stale levels inside the spread. If a new bid arrives at or above `best_ask_tick` (or vice versa):
- `HashMapMarketDepth` and `ROIVectorMarketDepth` automatically push the opposing best (`best_ask_tick` / `best_bid_tick`) outward via `depth_above` / `depth_below` so `best_bid_tick < best_ask_tick` is restored (**natural refresh**).
- By contrast, `BTreeMarketDepth` simply looks up `bid_depth.keys().last()` and `ask_depth.keys().next()`, so a single missing deletion leaves the book permanently crossed. (Note also in `BTreeMarketDepth::delete_order` line 312, on `Side::Buy` deletion when empty it currently checks `keys().next()` rather than `keys().last()`).

## `ROIVectorMarketDepth` Memory Layout

`ROIVectorMarketDepth::new(tick_size, lot_size, roi_lb, roi_ub)` allocates two fixed-size `Vec<f64>` arrays of length `(roi_ub_tick + 1 - roi_lb_tick)`:
- Index for price tick `t`: `idx = (t - roi_lb_tick) as usize`.
- Price for array index `i`: `(i as i64 + roi_lb_tick) as f64 * tick_size`.
- In Python (`py-hftbacktest`), `depth.bid_depth` and `depth.ask_depth` expose raw pointers directly as zero-copy NumPy `carray` views inside `@njit`, avoiding per-tick FFI calls when computing features across multiple price levels.

## Level-3 Market-By-Order (`L3MarketDepth`)

`HashMapMarketDepth`, `ROIVectorMarketDepth`, and `BTreeMarketDepth` implement `L3MarketDepth`:
- Maintains `orders: HashMap<OrderId, L3Order>` alongside aggregated `bid_depth` / `ask_depth`.
- `add_buy_order` / `add_sell_order` reject duplicate `order_id` with `BacktestError::OrderIdExist` and return `(prev_best_tick, new_best_tick)`.
- `delete_order` and `modify_order` return `(Side, prev_best_tick, new_best_tick)` (or `BacktestError::OrderNotFound`).
- Aggregated depth at a tick is removed when `(depth_qty / lot_size).round() as i64 == 0`.
- `clear_orders(Side)` clears one or both sides (e.g., on `DEPTH_CLEAR_EVENT` before a Start-Of-Day snapshot).

## `FusedHashMapMarketDepth` (Multi-Stream Fusion)

Used both offline (via `hftbacktest.data.FuseMarketDepth` in Python) and online (inside [[Live Trading and Connector Crate|connector]]'s `run_publish_task`), `FusedHashMapMarketDepth` merges streams with different granularities and latencies (e.g., Binance `depth@0ms` + `bookTicker`, or Bybit `orderbook.1` + `orderbook.50` + `orderbook.500`):

- Every price level stores `QtyTimestamp { qty, ts }`, alongside `best_bid_timestamp` and `best_ask_timestamp`.
- **`update_bid_depth` / `update_ask_depth`** (L2 updates): Drops updates older than the level's `ts`, and drops updates at/inside the current BBO if `ev.exch_ts < best_bid_timestamp` (or `best_ask_timestamp`). When a new bid crosses `best_ask_tick`, removes crossed ask levels and emits synthetic `SELL_EVENT | DEPTH_EVENT` deletion (`qty = 0.0`) events.
- **`update_best_bid` / `update_best_ask`** (L1 BBO updates): Discards outdated BBO ticks, ignores redundant BBO updates with unchanged price and qty (after updating `best_*_timestamp`), deletes crossed opposing levels, and when the BBO backs off (`best_bid_tick < prev_best_bid_tick` or `best_ask_tick > prev_best_ask_tick`), removes intermediate stale levels and emits synthetic deletion events (`qty = 0.0`).

## Source Files
- [depth/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/depth/mod.rs)
- [depth/hashmapmarketdepth.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/depth/hashmapmarketdepth.rs)
- [depth/roivectormarketdepth.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/depth/roivectormarketdepth.rs)
- [depth/btreemarketdepth.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/depth/btreemarketdepth.rs)
- [depth/fuse.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/depth/fuse.rs)

## Related Pages
- [[Data Pipeline and Validation]] — `FuseMarketDepth` and `create_last_snapshot`
- [[Live Trading and Connector Crate]] — `FusedHashMapMarketDepth` in `connector` publisher
- [[Python Bindings and Numba FFI]] — Zero-copy `ROIVectorMarketDepth.bid_depth` / `ask_depth` access in Numba
- [[Glossary and Roadmap]] — Pending `snapshot()` implementations
