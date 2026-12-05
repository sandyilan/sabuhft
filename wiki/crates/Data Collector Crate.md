---
title: Data Collector Crate
type: crate
tags:
  - hftbacktest
  - collector
  - data
  - websocket
status: current
updated: 2026-12-04
sources:
  - collector/Cargo.toml
  - collector/src/main.rs
  - collector/src/file.rs
  - collector/src/throttler.rs
  - collector/src/binance/mod.rs
  - collector/src/bybit/mod.rs
  - collector/src/hyperliquid/mod.rs
---

# Data Collector Crate

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Data Pipeline and Validation]], [[Live Trading and Connector Crate]]

The `collector` crate (`collector/`) is a standalone async Rust CLI binary that records raw WebSocket market data streams (plus REST order book snapshots on sequence gaps) into UTC date-rotated gzipped text files for downstream conversion by [[Data Pipeline and Validation]].

## CLI Usage

```bash
collector <PATH> <EXCHANGE> <SYMBOLS...>
```
Parsed with `clap` (`collector/src/main.rs`):
- `path`: Output directory where `{symbol_lowercase}_{YYYYMMDD}.gz` files are written.
- `exchange`: Exchange identifier (case-matched in `main.rs`).
- `symbols`: One or more symbol strings to subscribe to.

## Supported Exchanges & Streams

| Exchange Flag | Module | Subscribed Streams / Topics | Snapshot / Gap Recovery |
| :--- | :--- | :--- | :--- |
| `binancefutures` / `binancefuturesum` | `binancefuturesum` | `$symbol@trade`, `$symbol@bookTicker`, `$symbol@depth@0ms` | Yes (REST depth snapshot on `U != prev_u + 1` or start) |
| `binancefuturescm` | `binancefuturescm` | `$symbol@trade`, `$symbol@bookTicker`, `$symbol@depth@0ms` | Yes |
| `binance` / `binancespot` | `binance` | `$symbol@trade`, `$symbol@bookTicker`, `$symbol@depth@100ms` | Yes, gated by `Throttler::new(100)` (60s rolling window) |
| `bybit` | `bybit` | `orderbook.1.$symbol`, `orderbook.50.$symbol`, `orderbook.500.$symbol`, `publicTrade.$symbol` | No REST needed (Bybit sends WS snapshots directly) |
| `hyperliquid` | `hyperliquid` | `trades`, `l2Book`, `bbo` | No REST needed (`l2Book` delivers 20-level snapshots) |

*(Notice `binancefuturesum` and `binancefuturescm` contain a commented-out `$symbol@@markPrice@1s` stream in `main.rs`.)*

## Storage Format & File Rotation (`collector/src/file.rs`)

- **Pipeline**: Exchange tasks push `(DateTime<Utc>, symbol, raw_json_string)` onto a Tokio `unbounded_channel`, drained in `main.rs` until `Ctrl+C` (`signal::ctrl_c()`).
- **`Writer`**: Keys `RotatingFile` instances by `symbol.to_lowercase()`.
- **`RotatingFile`**: Writes gzip-compressed lines (`flate2::GzEncoder` with default compression) to `{path}/{symbol}_{YYYYMMDD}.gz`.
  - When the UTC calendar date changes (`datetime.date_naive() != self.date`), flushes/finishes the current `GzEncoder` and opens a new day file.
  - Also calls `finish()` on `Drop` to prevent truncated `.gz` streams on clean shutdown.
- **Line format**:
  ```text
  <local_recv_timestamp_nanos> <raw_json_payload>\n
  ```
  Notice that the first 19 digits of the nanosecond timestamp align with `timestamp_slice = 19` in the Python converters (`binancefutures.py`, `hyperliquid.py`, `mexc.py`).

## Rate-Limited Gap Recovery (`collector/src/throttler.rs`)

For Binance Spot (`collector/src/binance/mod.rs`), whenever `depthUpdate` exhibits `prev_u.is_none() || U != prev_u + 1` (sequence gap or initial sync), a background task fetches a depth snapshot via REST under `Throttler`:
- `Throttler::new(rate_limit)` guards an `Arc<Mutex<Vec<i64>>>` of execution timestamps in nanoseconds.
- Retains timestamps within the last `60_000_000_000` ns (60 seconds); if `exec_ts_.len() > rate_limit` (`100` for Spot, leaving margin under 120 req/min at depth-1000 weight 20 vs 2400/min), skips the snapshot fetch with a warning rather than triggering an IP ban.

## Source Files
- [collector/Cargo.toml](file:///Users/enjo/Downloads/hftbacktest-master/collector/Cargo.toml)
- [collector/src/main.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/main.rs)
- [collector/src/file.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/file.rs)
- [collector/src/throttler.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/throttler.rs)
- [collector/src/binance/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/binance/mod.rs)
- [collector/src/bybit/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/bybit/mod.rs)
- [collector/src/hyperliquid/mod.rs](file:///Users/enjo/Downloads/hftbacktest-master/collector/src/hyperliquid/mod.rs)

## Related Pages
- [[Strategy Patterns and Research Playbook]] — Collecting local feed data to match live feed latency
