---
title: Core Engine and Derive Crates
type: crate
tags:
  - hftbacktest
  - rust
  - crate
  - macros
  - io
status: current
updated: 2026-12-04
sources:
  - hftbacktest/Cargo.toml
  - hftbacktest/src/lib.rs
  - hftbacktest/src/backtest/data/mod.rs
  - hftbacktest/src/backtest/data/reader.rs
  - hftbacktest/src/backtest/data/npy/mod.rs
  - hftbacktest/src/backtest/recorder.rs
  - hftbacktest/src/utils/aligned.rs
  - hftbacktest/src/utils/mod.rs
  - hftbacktest-derive/Cargo.toml
  - hftbacktest-derive/src/lib.rs
---

# Core Engine and Derive Crates

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Event Model and Bitflags]], [[Python Bindings and Numba FFI]]

The workspace core consists of `hftbacktest` (`v0.9.4`) and its companion proc-macro crate `hftbacktest-derive` (`v0.2.0`).

## `hftbacktest` Crate (`hftbacktest/`)

### Feature Flags (`hftbacktest/Cargo.toml`)
- `default = ["backtest", "live"]`
- `backtest`: Enables `backtest` module (`zip`, `uuid`, `nom`, `hftbacktest-derive`).
- `live`: Enables `live` module (`chrono`, `tokio`, `futures-util`, `iceoryx2`, `rand`, `toml`, `serde`).
- `s3`: Enables reading `.npy` and `.npz` files from `s3://bucket/key` URIs via `aws-config` and `aws-sdk-s3` (requires `AWS_PROFILE` environment variable; creates an internal Tokio runtime per `read_s3_object` call).

### Memory Alignment & Zero-Copy `Data<D>`
- **`AlignedArray<T, ALIGNMENT>`** (`hftbacktest/src/utils/aligned.rs`): Custom allocator wrapper allocating memory aligned to `CACHE_LINE_SIZE = 64` bytes, supporting `into_raw()` / `from_raw()`.
- **`DataPtr` and `Data<D>`** (`hftbacktest/src/backtest/data/mod.rs`): `Data<D>` (`Rc<DataPtr>` + byte `offset`) views raw byte buffers as `D` (`unsafe trait POD`) either as owned 64-byte-aligned buffers (`from_data`, NPY reader) or unmanaged external pointers (`DataPtr::from_ptr`, used by Python NumPy zero-copy integration!).
- **NPY/NPZ Parser** (`hftbacktest/src/backtest/data/npy/mod.rs`):
  - Supports **NumPy format v1.0** (`\x93NUMPY\x01\x00`), C-order (`fortran_order = False`), 1-D structured arrays.
  - Validates field types against `D::descr()` (printing a warning if field names differ while types match, or failing with `InvalidData` on type mismatch).
  - Enforces `(10 + header_len) % 64 == 0` so structured `Event` rows sit directly on 64-byte cache-line boundaries for zero-copy pointer casting.

### Parallel `Reader<D>` & Reference-Counted `Cache<D>`
Because each asset has **two** processors (`local` and `exch`) reading the same chronological dataset at slightly shifted timestamps (`local_ts` vs `exch_ts`):
- `Reader<D>` shares a `Cache<D>` (`Rc<RefCell<HashMap<String, CachedData<D>>>>`) across its clones (`local.reader` and `exch.reader`).
- `CachedData` tracks a checkout `count`: when `local` or `exch` finishes a file chunk and calls `reader.release(...)`, the buffer is evicted from memory only when `count` drops to `0`.
- With `.parallel_load(true)` (note: `L2AssetBuilder::new()` and `ReaderBuilder::default()` set `parallel_load: false` in Rust, while Python `BacktestAsset::new()` sets `parallel_load: true`), `Reader::next_data()` pre-spawns a background OS thread (`std::thread::spawn`) to load and optionally run `DataPreprocess` (e.g., `FeedLatencyAdjustment`) on file `data_num + 1` while `data_num` is actively simulated.

### `BacktestRecorder` (`hftbacktest/src/backtest/recorder.rs`)
Implements `Recorder` for `Backtest<MD>`:
- Records `Record { timestamp, price (mid), position, balance, fee, num_trades, trading_volume, trading_value }` per asset on `.record(&hbt)`.
- Exports via `.to_csv(prefix, dir_path)` (`{prefix}{asset_no}.csv`) or `.to_npz(path)` (DEFLATE-compressed `.npz` containing `0.npy`, `1.npy`, ... written with `#[derive(NpyDTyped)]`).

### Utilities (`hftbacktest/src/utils/mod.rs`)
- `get_precision(tick_size: f64) -> usize`: Counts decimal digits in `tick_size.to_string()` (warned in doc comment not to pass computed floats).

---

## `hftbacktest-derive` Crate (`hftbacktest-derive/`)

Provides two procedural macros (`hftbacktest-derive/src/lib.rs`):

1. **`#[proc_macro_derive(NpyDTyped)]`**:
   Generates `impl NpyDTyped for Struct` at compile time, mapping Rust primitive fields (`f64`/`f32`, `i64`/`i32`/`i16`/`i8`, `u64`/`u32`/`u16`/`u8`, `bool`) to endian-prefixed NumPy dtypes (`<f8`, `<i8`, `<u8`, etc.) for `Event`, `OrderLatencyRow`, and `Record`.

2. **`build_asset!(asset, MarketDepthType, [AssetTypes], [LatencyModels], [QueueModels], [ExchangeKinds], [FeeModels])`**:
   Generates the exhaustive Cartesian-product `match` block used by `py-hftbacktest` (`build_hashmap_backtest` and `build_roivec_backtest`) to instantiate statically typed `Local`/`L3Local` + `NoPartialFillExchange`/`PartialFillExchange`/`L3NoPartialFillExchange` pairs inside `Box<dyn LocalProcessor<MD>>` and `Box<dyn Processor>` without dynamic dispatch inside the inner depth/queue loops.
   - Automatically selects `L3Local` + `L3NoPartialFillExchange` whenever the queue model is `L3FIFOQueueModel`.
   - Applies `initial_snapshot` (from `.npz` `"data"` or in-memory `Data`) to both local and exchange `MarketDepth` instances.
   - Injects `FeedLatencyAdjustment` preprocessor when `asset.latency_offset != 0`.

## Source Files
- [hftbacktest/Cargo.toml](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/Cargo.toml)
- [hftbacktest/src/lib.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/lib.rs)
- [hftbacktest/src/backtest/data/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/data/mod.rs)
- [hftbacktest/src/backtest/data/reader.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/data/reader.rs)
- [hftbacktest/src/backtest/data/npy/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/data/npy/mod.rs)
- [hftbacktest/src/backtest/recorder.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/recorder.rs)
- [hftbacktest-derive/src/lib.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest-derive/src/lib.rs)

## Related Pages
- [[Market Depth Engines]] — Depth implementations wired by `build_asset!`
- [[Latency, Asset, and Fee Models]] — `FeedLatencyAdjustment` and `OrderLatencyRow` schemas
- [[Data Pipeline and Validation]] — Producing cache-line-aligned `.npz` files
