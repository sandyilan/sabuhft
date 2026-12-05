---
title: Python Bindings and Numba FFI
type: crate
tags:
  - hftbacktest
  - python
  - pyo3
  - numba
  - ffi
  - stats
status: current
updated: 2026-12-04
sources:
  - py-hftbacktest/Cargo.toml
  - py-hftbacktest/pyproject.toml
  - py-hftbacktest/src/lib.rs
  - py-hftbacktest/src/backtest.rs
  - py-hftbacktest/src/depth.rs
  - py-hftbacktest/src/order.rs
  - py-hftbacktest/src/fuse.rs
  - py-hftbacktest/src/live.rs
  - py-hftbacktest/hftbacktest/__init__.py
  - py-hftbacktest/hftbacktest/binding.py
  - py-hftbacktest/hftbacktest/intrinsic.py
  - py-hftbacktest/hftbacktest/order.py
  - py-hftbacktest/hftbacktest/state.py
  - py-hftbacktest/hftbacktest/recorder.py
  - py-hftbacktest/hftbacktest/stats/stats.py
  - py-hftbacktest/hftbacktest/stats/metrics.py
  - py-hftbacktest/hftbacktest/stats/utils.py
  - py-hftbacktest/tests/test_hftbacktest.py
---

# Python Bindings and Numba FFI

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Core Engine and Derive Crates]], [[Dual-Timeline Simulation Engine]], [[Strategy Patterns and Research Playbook]]

`py-hftbacktest` (`v2.4.4`, built with `maturin`, compiled as `cdylib` `hftbacktest._hftbacktest`) brings Rust simulation performance into Python **`@njit` loops with zero Python interpreter overhead**.

## Two-Layer Bridge Architecture

Instead of crossing PyO3 on every simulation step (which would require acquiring the GIL inside `@njit` or falling back to object mode), `py-hftbacktest` splits setup from execution:

```mermaid
flowchart LR
    PY["Python Setup\nBacktestAsset / LiveInstrument"] -->|"PyO3 (_hftbacktest)"| BUILD["build_hashmap_backtest /\nbuild_roivec_backtest"]
    BUILD -->|"Box::into_raw as usize"| PTR["Raw Rust Pointer (voidptr)"]
    PTR --> JIT["Numba @jitclass\nHashMapMarketDepthBacktest_\nROIVectorMarketDepthBacktest_"]
    JIT -->|"ctypes.CDLL(_hftbacktest.__file__)\ndirect C-ABI symbols"| EXTC["extern 'C' Rust functions\n(backtest.rs, depth.rs, order.rs)"]
    EXTC -->|"numba.carray + @intrinsic"| ZERO["Zero-Copy NumPy Views\n(Order, StateValues, last_trades, bid/ask_depth)"]
```

1. **Setup via PyO3 (`py-hftbacktest/src/lib.rs`)**:
   - `BacktestAsset` (`#[pyclass(subclass)]`, wrapped in Python `BacktestAsset` subclass to accept NumPy arrays via `data.ctypes.data` + `DataPtr::from_ptr`) configures data, latency, asset type, fee model, queue model, exchange model, ROI bounds, and `parallel_load` (default `True` in Python).
   - `build_hashmap_backtest` / `build_roivec_backtest` invoke `build_asset!` from [[Core Engine and Derive Crates|hftbacktest-derive]], reject `(L3FIFOQueueModel, PartialFillExchange)` with `PyValueError("L3PartialFillExchange is unsupported.")`, box the `Backtest`, and return `Box::into_raw(Box::new(hbt)) as usize`.
   - `LiveInstrument`, `build_hashmap_livebot`, and `build_roivec_livebot` are conditionally compiled behind `#[cfg(feature = "live")]` (note `py-hftbacktest/Cargo.toml` enables `["backtest", "s3"]` by default, not `live`).
2. **Hot-Loop Execution via `ctypes` + Numba (`binding.py`, `intrinsic.py`)**:
   - Loads `CDLL(_hftbacktest.__file__)` and binds C-ABI functions (`hashmapbt_*`, `roivecbt_*`, `hashmapdepth_*`, `roivecdepth_*`, `orders_*`, `fusemarketdepth_*`, and optionally `hashmaplive_*` / `roiveclive_*`).
   - Four custom Numba `@intrinsic` primitives (`intrinsic.py`)—`ptr_from_val`, `val_from_ptr`, `address_as_void_pointer`, `is_null_ptr`—allow `@jitclass` wrappers (`HashMapMarketDepthBacktest_`, `ROIVectorMarketDepthBacktest_`, `OrderDict_`, `Values_`, `Order_`, `StateValues_`, `FuseMarketDepth_`) to pass out-pointers and map Rust structs directly into `numba.carray(..., dtype=...)`.
   - Iterating orders in `@njit` uses `OrderDict.values()` with either `while True: o = values.next(); if o is None: break` or `while values.has_next(): o = values.get()` (`orders_values_next` automatically frees the boxed Rust iterator on `None`).

## Return Codes (`handle_result`)

Every stepping / order method returns an `int64` status code (`0` = `ElapseResult::Ok`):

| Code | Meaning | Source |
| :--- | :--- | :--- |
| `0` | `ElapseResult::Ok` | Success |
| `1` | `ElapseResult::EndOfData` | End of historical feed |
| `2` | `ElapseResult::MarketFeed` | Returned on feed event (`wait_next_feed`) |
| `3` | `ElapseResult::OrderResponse` | Returned on order response |
| `10..15, 100` | `BacktestError` | `10` OrderIdExist, `11` OrderRequestInProcess, `12` OrderNotFound, `13` InvalidOrderRequest, `14` InvalidOrderStatus, `15` EndOfData, `100` DataError |
| `16..19` | `BotError` (Live) | `16` InstrumentNotFound, `17` Timeout, `18` Interrupted, `19` Custom |

## `Recorder` and `stats` Reporting Module

### `Recorder` (`py-hftbacktest/hftbacktest/recorder.py`)
- Preallocates a 2D NumPy structured array `(record_size, num_assets)` of `record_dtype` inside `@jitclass Recorder_`.
- Calling `recorder.record(hbt)` inside `@njit` snapshots `(timestamp, mid_price, position, balance, fee, num_trades, trading_volume, trading_value)` for every asset (raises `IndexError` if `record_size` is exceeded).
- `to_npz(file)` writes compressed `.npz` keyed by `'0'`, `'1'`, ...; `get(asset_no)` slices recorded rows.

### `stats` Module (`py-hftbacktest/hftbacktest/stats/`)
Backed by **Polars** (`polars`, `matplotlib`, `holoviews`):
- `LinearAssetRecord(data)` / `InverseAssetRecord(data)` compute `equity_wo_fee` and incremental `num_trades_`, `trading_volume_`, `trading_value_` (computing diffs across `num_trades` / `trading_volume` / `trading_value` or approximating from `position.diff()` if absent).
- Fluent builder: `.contract_size(1.0).time_unit('ns').resample('10s').monthly() | .daily()`.
- Default metrics (`Record.DEFAULT_METRICS`): `SR`, `Sortino`, `Ret`, `MaxDrawdown`, `DailyNumberOfTrades`, `DailyTradingValue`, `ReturnOverMDD`, `ReturnOverTrade`, `MaxPositionValue`.
- Additional metrics (`metrics.py`): `AnnualRet`, `NumberOfTrades`, `TradingVolume`, `DailyTradingVolume`, `TradingValue` (named `'Turnover'` when `book_size` is supplied), `MeanPositionValue`, `MedianPositionValue`, `MaxLeverage`.
- Note: `SR` and `Sortino` default to `trading_days_per_year = 252` (pass `365` for 24/7 crypto) and scale by $\sqrt{\text{samples\_per\_day} \times \text{trading\_days\_per\_year}}$, making them sensitive to `.resample()` frequency.

## Verified Quirks in `py-hftbacktest` Source
When inspecting or maintaining the Python bindings, keep these exact observations in mind:
1. **`Order.tick_size` (`order.py:116-120`)**: The Python property currently returns `self.arr[0].price_tick` instead of `self.arr[0].tick_size` (use `hbt.depth(asset_no).tick_size` if you need tick size in Python `@njit`).
2. **`ROIVectorMarketDepth.best_bid_qty` / `best_ask_qty` (`binding.py:280-291`)**: Although `roivecdepth_best_bid_qty` and `roivecdepth_best_ask_qty` are properly bound on lines 204-210, the property bodies call `roivecdepth_best_bid(self.ptr)` and `roivecdepth_best_ask(self.ptr)`.
3. **`__init__.py` exports (`__init__.py:20-32, 66-113`)**: `FOK`, `IOC`, `PARTIALLY_FILLED`, `REJECTED`, and `HashMapMarketDepthLiveBot` are defined in `order.py` / `binding.py` (when `LIVE_FEATURE` is enabled), whereas `__init__.py` top-level imports `GTC`, `GTX`, `LIMIT`, `MARKET`, `NONE`, `NEW`, `EXPIRED`, `FILLED`, `CANCELED`, and wraps `ROIVectorMarketDepthLiveBot` (so import `FOK`/`IOC`/`HashMapMarketDepthLiveBot_` directly from `hftbacktest.order` / `hftbacktest.binding` if needed).
4. **JIT Import Overhead (`docs/jit_compilation_overhead.rst`)**: Importing `hftbacktest` compiles all `@jitclass` wrappers (~a few seconds); use `@njit(cache=True)` on strategy functions to cache strategy compilation.

## Source Files
- [py-hftbacktest/src/lib.rs](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/src/lib.rs)
- [py-hftbacktest/src/backtest.rs](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/src/backtest.rs)
- [py-hftbacktest/src/depth.rs](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/src/depth.rs)
- [py-hftbacktest/src/order.rs](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/src/order.rs)
- [py-hftbacktest/hftbacktest/__init__.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/__init__.py)
- [py-hftbacktest/hftbacktest/binding.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/binding.py)
- [py-hftbacktest/hftbacktest/intrinsic.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/intrinsic.py)
- [py-hftbacktest/hftbacktest/order.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/order.py)
- [py-hftbacktest/hftbacktest/recorder.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/recorder.py)
- [py-hftbacktest/hftbacktest/stats/stats.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/stats/stats.py)
- [py-hftbacktest/hftbacktest/stats/metrics.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/stats/metrics.py)

## Related Pages
- [[Event Model and Bitflags]] — Memory layouts of `Event`, `Order`, and `StateValues`
- [[Market Depth Engines]] — `HashMapMarketDepth` vs `ROIVectorMarketDepth`
- [[Latency, Asset, and Fee Models]] — `LinearAsset` vs `InverseAsset` equity parity
- [[Data Pipeline and Validation]] — NumPy `.npz` preparation and `FuseMarketDepth`
