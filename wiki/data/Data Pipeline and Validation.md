---
title: Data Pipeline and Validation
type: data
tags:
  - hftbacktest
  - data
  - validation
  - fusion
  - converters
status: current
updated: 2026-12-04
sources:
  - docs/data.rst
  - docs/migration2.rst
  - py-hftbacktest/hftbacktest/data/validation.py
  - py-hftbacktest/hftbacktest/data/utils/binancefutures.py
  - py-hftbacktest/hftbacktest/data/utils/binancehistmktdata.py
  - py-hftbacktest/hftbacktest/data/utils/bybit.py
  - py-hftbacktest/hftbacktest/data/utils/bybithistmktdata.py
  - py-hftbacktest/hftbacktest/data/utils/databento.py
  - py-hftbacktest/hftbacktest/data/utils/difforderbooksnapshot.py
  - py-hftbacktest/hftbacktest/data/utils/feed_order_latency.py
  - py-hftbacktest/hftbacktest/data/utils/hyperliquid.py
  - py-hftbacktest/hftbacktest/data/utils/mexc.py
  - py-hftbacktest/hftbacktest/data/utils/migration2.py
  - py-hftbacktest/hftbacktest/data/utils/snapshot.py
  - py-hftbacktest/hftbacktest/data/utils/tardis.py
---

# Data Pipeline and Validation

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Data Collector Crate]], [[Event Model and Bitflags]], [[Market Depth Engines]]

sabuHFT consumes 1-D NumPy structured arrays (`.npy`, `.npz` under key `'data'`, or in-memory `ndarray`s) of 64-byte [[Event Model and Bitflags|Event]] records, optionally preceded by a Start-Of-Day (SOD) or End-Of-Day (EOD) snapshot.

## Pipeline Overview

```mermaid
flowchart LR
    RAW["Raw Feeds\n(collector .gz / Tardis / Databento / Exchange Hist)"] --> PARSE["Exchange Converter\n(parse JSON/CSV/DBN -> Event[])"]
    PARSE --> FUSE["Optional: FuseMarketDepth\nor DiffOrderBookSnapshot"]
    FUSE --> LAT["correct_local_timestamp\n(eliminate negative feed latency)"]
    LAT --> ORD["correct_event_order\n(split out-of-order EXCH / LOCAL)"]
    ORD --> VAL["validate_event_order\n(assert monotonic timestamps)"]
    VAL --> NPZ["Save .npz (data=...)"]
    NPZ --> SNAP["create_last_snapshot\n(SOD/EOD book bootstrap)"]
    NPZ --> OLAT["generate_order_latency\n(synthetic IntpOrderLatency)"]
```

## Two Strict Data Invariants (`docs/data.rst`, `validation.py`)

1. **Positive Feed Latency (`local_ts >= exch_ts`)**:
   Clock skew between exchange and collector machines (without PTP synchronization) can produce `local_ts < exch_ts`.
   - `correct_local_timestamp(data, base_latency)` finds `min(local_ts - exch_ts)`. If negative, it shifts every `local_ts` forward in-place by `-min_latency + base_latency`.
2. **Chronological Ordering Per Timeline**:
   Different streams (e.g. `trade` vs `depth@0ms`) can arrive out of exchange order: an event with an earlier `exch_ts` may have a later `local_ts`.
   - `correct_event_order(data, sorted_exch_index, sorted_local_index)` performs a two-pointer merge over `argsort('exch_ts', kind='mergesort')` and `argsort('local_ts', kind='mergesort')`:
     - If both cursors point to the exact same `(exch_ts, local_ts)` event, emits **one** row with `EXCH_EVENT | LOCAL_EVENT`.
     - Otherwise, emits separate rows tagged with only `EXCH_EVENT` (at `exch_ts`) and only `LOCAL_EVENT` (at `local_ts`), preserving causality on both the exchange and local timelines!
   - `validate_event_order(data)` raises `ValueError` if `np.diff(exch_ts[EXCH_EVENT]) < 0` or `np.diff(local_ts[LOCAL_EVENT]) < 0`.

> [!WARNING] NPY 64-Byte Alignment
> Rust's `read_npy` requires `(10 + header_len) % 64 == 0`. Standard `np.savez_compressed` / `np.save` writes 64-byte padded NPY headers by default in NumPy, matching `CACHE_LINE_SIZE = 64`.

## Converters & Utilities (`hftbacktest.data.utils`)

| Module | Function(s) | Input Format | Special Handling |
| :--- | :--- | :--- | :--- |
| `binancefutures` | `convert` | `collector` `.gz` lines (`depth@0ms`, `trade`, opt `'m'` markPrice `100`/`101`/`102`, `'t'` bookTicker `103`/`104`) | `timestamp_slice = 19` (`ns`), `timestamp_mul = 1_000_000` (`ms -> ns`); filters `X == 'MARKET'` trades |
| `binancehistmktdata` | `convert`, `convert_snapshot` | Official Binance historical CSV data | Lacks `local_ts`; injects artificial `feed_latency` |
| `bybit` | `convert_depth`, `convert_fused` | `collector` `.gz` (`orderbook.1`, `orderbook.50`, `orderbook.500`, `publicTrade`) | `convert_fused` uses `FuseMarketDepth` (`_Fuse`) to fuse multi-depth & L1 feeds |
| `bybithistmktdata` | `convert` | Bybit historical `.zip` depth + `.csv.gz` trades | Lacks `local_ts`; adds artificial `feed_latency` |
| `tardis` | `convert`, `convert_fuse` | Tardis `.csv.gz` (`trades`, `incremental_book_L2`, `book_ticker`) | **Trade files must precede depth files** so `ProbQueueModel` doesn't double-count trades; `snapshot_mode`: `'process'`, `'ignore_sod'`, `'ignore'` |
| `databento` | `convert` | Databento DBN `.mbo.dbn.zst` (`file_type='mbo'`) | Converts MBO actions `A`/`C`/`M`/`R`/`T`/`F` into L3 events (`ADD_ORDER`, `CANCEL_ORDER`, `MODIFY_ORDER`, `DEPTH_CLEAR`, `TRADE`, `FILL`); adjusts CME SOD snapshot `exch_ts = local_ts` |
| `hyperliquid` | `convert` | `collector` `.gz` (`trades`, `l2Book`, `bbo`) | Uses `DiffOrderBookSnapshot` to convert 20-level `l2Book` snapshots into incremental `DEPTH_EVENT` diffs & deletions |
| `mexc` | `convert` | `collector` `.gz` (`limit.depth`, `increase.depth`, trades) | Parses MEXC spot depth & trade streams |
| `difforderbooksnapshot` | `DiffOrderBookSnapshot` | `@jitclass` helper | Computes `INSERTED` / `CHANGED` / `IN_THE_BOOK_DELETION` / `OUT_OF_BOOK_DELETION_*` diffs between successive N-level book snapshots |
| `snapshot` | `create_last_snapshot` | Converted `.npz` + optional initial snapshot | Runs `HashMapMarketDepthBacktest._goto_end()` and dumps `depth.snapshot()` to `.npz` (`data=...`) for next day's `initial_snapshot` |
| `feed_order_latency` | `generate_order_latency` | Converted `.npz` | Resamples feed latency via Polars (`1s` default) into `OrderLatencyRow` (`req_ts`, `exch_ts`, `resp_ts`) |
| `migration2` | `convert` | Legacy v1 `.npz` (SOA) | Converts v1 arrays (`-1` timestamps, separate `side`) into v2 AOS `Event` arrays (`ts_mul = 1000` default for `us -> ns`) |

## Source Files
- [docs/data.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/data.rst)
- [docs/migration2.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/migration2.rst)
- [py-hftbacktest/hftbacktest/data/validation.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/data/validation.py)
- [py-hftbacktest/hftbacktest/data/utils/tardis.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/data/utils/tardis.py)
- [py-hftbacktest/hftbacktest/data/utils/databento.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/data/utils/databento.py)
- [py-hftbacktest/hftbacktest/data/utils/snapshot.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/data/utils/snapshot.py)
- [py-hftbacktest/hftbacktest/data/utils/feed_order_latency.py](file:///Users/enjo/Downloads/hftbacktest-master/py-hftbacktest/hftbacktest/data/utils/feed_order_latency.py)

## Related Pages
- [[Core Engine and Derive Crates]] — Rust `Reader`, `Cache`, and `.npy`/`.npz` alignment checks
- [[Exchange and Queue Fill Models]] — Why `tardis` trade ordering prevents `ProbQueueModel` double-counting
- [[Latency, Asset, and Fee Models]] — `OrderLatencyRow` consumed by `IntpOrderLatency`
