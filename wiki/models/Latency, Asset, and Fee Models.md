---
title: Latency, Asset, and Fee Models
type: model
tags:
  - hftbacktest
  - models
  - latency
  - fees
  - accounting
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/backtest/models/latency.rs
  - hftbacktest/src/backtest/models/fee.rs
  - hftbacktest/src/backtest/assettype.rs
  - hftbacktest/src/backtest/state.rs
  - hftbacktest/src/backtest/data/reader.rs
  - docs/latency_models.rst
---

# Latency, Asset, and Fee Models

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Exchange and Queue Fill Models]], [[Data Pipeline and Validation]]

Accurate simulation requires faithful modeling of network/matching latencies, contract settlement geometry, and maker/taker fee schedules.

## Three Latency Dimensions

1. **Feed latency** (`local_ts - exch_ts`): Driven directly by the two timestamps stored in each `Event`. Can be shifted globally per asset via `.latency_offset(offset)` using `FeedLatencyAdjustment`, which adds `offset` to `data[i].local_ts` and validates `local_ts > exch_ts`.
2. **Order entry latency** (`LatencyModel::entry(timestamp, order)`): Delay between `Local::submit_order` / `cancel` / `modify` and `Exch::process_recv_order`.
3. **Order response latency** (`LatencyModel::response(timestamp, order)`): Delay between `Exch::respond` and `Local::process_recv_order`.

### `ConstantLatency`
Returns fixed `entry_latency` and `response_latency` (in the same timestamp unit as the dataset, recommended nanoseconds). Negative values trigger immediate local rejection in `OrderBus` (see [[Dual-Timeline Simulation Engine]]).

### `IntpOrderLatency`
Interpolates historical order latencies from `OrderLatencyRow` records (`#[repr(C, align(32))]`, 32 bytes):
- `req_ts: i64` — Local request timestamp.
- `exch_ts: i64` — Exchange processing timestamp (`<= 0` marks an exchange rejection / congestion failure).
- `resp_ts: i64` — Local response receipt timestamp.
- `_padding: i64` — Alignment padding.

Interpolation rules (`hftbacktest/src/backtest/models/latency.rs`):
- **Before first row / after last row**: Clamps to first or last row's latency (`exch_ts - req_ts` or `resp_ts - exch_ts`).
- **Linear interpolation**: Finds bracket `[row, next_row)` (`req_ts <= ts < next_req_ts` for entry; `exch_ts <= ts < next_exch_ts` for response) and linearly interpolates latency `lat1 -> lat2`.
- **Negative rejection convention**: If `row.exch_ts <= 0 || next_row.exch_ts <= 0`, `entry()` returns `-intp(ts, req1, resp1 - req1, req2, resp2 - req2)`. `LocalToExch::request` detects `order_entry_latency < 0`, runs the rejection callback (`order.req = Status::Rejected`), and schedules the rejection notice back at `local_timestamp - order_entry_latency`.
- **Cross-region adjustment**: `OrderLatencyAdjustment(latency_offset)` adds `latency_offset` to `exch_ts` and `2 * latency_offset` to `resp_ts` (modeling round-trip travel delta between colocation regions, e.g., AWS Tokyo vs AWS Singapore).

> [!TIP] Synthetic Order Latency
> When live order-roundtrip logs are unavailable, `hftbacktest.data.utils.feed_order_latency.generate_order_latency` resamples feed latency (`local_ts - exch_ts`) and computes `mul_entry * feed_latency + offset_entry` and `mul_resp * feed_latency + offset_resp`. See [[Data Pipeline and Validation]].

## Asset Types & Accounting (`State<AT, FM>`)

Every fill invokes `State::apply_fill(&mut self, order: &Order)` (`hftbacktest/src/backtest/state.rs`):
```rust
let amount = self.asset_type.amount(order.exec_price(), order.exec_qty);
self.state_values.position += order.exec_qty * side_sign;   // +1.0 (Buy) / -1.0 (Sell)
self.state_values.balance -= amount * side_sign;
self.state_values.fee += self.fee_model.amount(order, amount);
self.state_values.num_trades += 1;
self.state_values.trading_volume += order.exec_qty;
self.state_values.trading_value += amount;
```

| Asset Type | `amount(exec_price, qty)` | `equity(price, balance, position, fee)` | Use Case |
| :--- | :--- | :--- | :--- |
| `LinearAsset(contract_size)` | `contract_size * exec_price * qty` | `balance + contract_size * position * price - fee` | Spot, USDT-margined futures |
| `InverseAsset(contract_size)` | `contract_size * qty / exec_price` | `-balance - contract_size * position / price - fee` | Coin-margined inverse contracts (e.g., USD-denominated BTC perp) |

Note the sign convention in `InverseAsset`: because `balance` tracks `-amount * side_sign` in base currency (`qty / price`), `equity` flips the sign (`-balance - contract_size * position / price - fee`). Both `LinearAssetRecord` and `InverseAssetRecord` in [[Python Bindings and Numba FFI|py-hftbacktest stats]] mirror these exact formulas.

## Fee Models (`FeeModel`)

Fee structures pair a `FeeModel` with either `CommonFees(maker_fee, taker_fee)` or `DirectionalFees(common_fees, buyer_fee, seller_fee)` (negative values represent maker rebates):

| Model | `CommonFees` Formula | `DirectionalFees` Formula |
| :--- | :--- | :--- |
| `TradingValueFeeModel` | `(maker ? maker_fee : taker_fee) * amount` | `(maker/taker_fee + buyer/seller_fee) * amount` |
| `TradingQtyFeeModel` | `(maker ? maker_fee : taker_fee) * order.exec_qty` | `(maker/taker_fee) * order.exec_qty + (buyer/seller_fee) * amount` |
| `FlatPerTradeFeeModel` | `maker ? maker_fee : taker_fee` | *(CommonFees only)* |

*(Python `BacktestAsset` currently exposes `CommonFees` constructors: `trading_value_fee_model`, `trading_qty_fee_model`, `flat_per_trade_fee_model`.)*

## Source Files
- [backtest/models/latency.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/models/latency.rs)
- [backtest/models/fee.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/models/fee.rs)
- [backtest/assettype.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/assettype.rs)
- [backtest/state.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/state.rs)
- [docs/latency_models.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/latency_models.rst)

## Related Pages
- [[Core Engine and Derive Crates]] — `Reader` preprocessing & `FeedLatencyAdjustment`
- [[Strategy Patterns and Research Playbook]] — Collecting live order latency via `order_recv_hook`
