---
title: Exchange and Queue Fill Models
type: model
tags:
  - hftbacktest
  - models
  - exchange
  - queue
  - execution
status: current
updated: 2026-12-04
sources:
  - hftbacktest/src/backtest/proc/nopartialfillexchange.rs
  - hftbacktest/src/backtest/proc/partialfillexchange.rs
  - hftbacktest/src/backtest/proc/l3_nopartialfillexchange.rs
  - hftbacktest/src/backtest/models/queue.rs
  - docs/order_fill.rst
---

# Exchange and Queue Fill Models

> Back to [[index|sabuHFT Brain Wiki]] · Related: [[Dual-Timeline Simulation Engine]], [[Market Depth Engines]], [[Latency, Asset, and Fee Models]]

Because `hftbacktest` performs **market-data replay** (recorded trades and order book updates cannot react to simulated orders), all execution models operate under the **zero market-impact assumption**: your order size is small enough not to alter subsequent market depth or trade flow.

Order fill simulation is split cleanly into two layers:
1. **Exchange Processor** (`NoPartialFillExchange`, `PartialFillExchange`, `L3NoPartialFillExchange`) — determines crossing fills, aggressive liquidity-taking fills, and trade/depth triggers.
2. **Queue Model** (`RiskAdverseQueueModel`, `ProbQueueModel`, `L3FIFOQueueModel`) — tracks your resting order's queue position at its price tick.

## Exchange Processors Compared

| Exchange Model | Feed Level | Partial Fills | Market-Taking Execution | Modify Queue Reset |
| :--- | :--- | :--- | :--- | :--- |
| `NoPartialFillExchange` | L2 | No (all-or-nothing) | Crossing `Limit` (`GTC`/`IOC`/`FOK`) or `Market` fills full `qty` at `best_ask_tick` / `best_bid_tick` | Resets queue if `price_tick` changes or `qty > prev_leaves_qty` (`RESET_QUEUE_POS = false`) |
| `PartialFillExchange` | L2 | Yes (maker & taker) | Walks visible book levels: `GTC` sweeps `best..price_tick` and fills remainder at `price_tick`; `IOC` sweeps and expires remainder; `FOK` checks cumulative qty first; `Market` sweeps 100 ticks from best | Same (`RESET_QUEUE_POS = false`) |
| `L3NoPartialFillExchange` | L3 (MBO) | No (`L3PartialFillExchange` unimplemented) | Same crossing/market-taking as `NoPartialFillExchange` (`GTC`/`GTX`/`FOK`/`IOC`, `Limit`/`Market`) | Delegates to `L3QueueModel::modify_backtest_order` |

### Passive Maker Fill Conditions (L2)
For a resting **Buy** order at `order.price_tick` (symmetrically inverted for **Sell**):
1. **Book crossing**: `new_best_ask_tick <= order.price_tick` -> immediate full maker fill at `order.price_tick`.
2. **Trade through**: incoming sell trade at `trade_px_tick < order.price_tick` -> immediate full maker fill at `order.price_tick`.
3. **Trade at level**: incoming sell trade at `trade_px_tick == order.price_tick` -> calls `queue_model.trade(order, qty, &depth)`, then `queue_model.is_filled(order, &depth)`.
   - `NoPartialFillExchange` fills if `is_filled(...) > 0.0`.
   - `PartialFillExchange` fills `min(is_filled(...), order.leaves_qty)` (`PartiallyFilled` if remainder > 0 lots, else `Filled`).

> [!IMPORTANT] Post-Only (`TimeInForce::GTX`) & Non-Crossing `FOK`/`IOC`
> On order acknowledgement (`ack_new`), if a `GTX` limit order crosses or touches the opposing best (`buy >= best_ask_tick` or `sell <= best_bid_tick`), it immediately transitions to `Status::Expired`. Conversely, if an `IOC` or `FOK` limit order does **not** cross the opposing best, it also expires immediately.

## Level-2 Queue Models (`QueueModel<MD>`)

### 1. `RiskAdverseQueueModel`
The most conservative L2 queue model:
- **On `new_order`**: initializes `front_q_qty` (`f64`) to the current depth at `order.price_tick`.
- **On `trade`**: decrements `front_q_qty -= qty`.
- **On `depth`**: `front_q_qty = front_q_qty.min(new_qty)` — depth decreases only advance your position by capping `front_q_qty` at the remaining total level size (cancellations are assumed to come from behind you whenever possible).
- **On `is_filled`**: `exec = (-front_q_qty / lot_size).round() as i64`; if `exec > 0`, resets `front_q_qty = 0.0` and returns `exec * lot_size`.

### 2. `ProbQueueModel<P, MD>`
Probabilistic queue model (after Almgren / Rigtorp / Quant.SE #3782) storing `QueuePos { front_q_qty, cum_trade_qty }`:
- **Trade deduplication**: When a trade happens, `front_q_qty -= qty` and `cum_trade_qty += qty`. When the subsequent depth update arrives (`prev_qty -> new_qty`), `chg = (prev_qty - new_qty) - cum_trade_qty` and `cum_trade_qty` is reset to `0.0`, preventing double-counting of trades that also reduce book depth. (Hence why `tardis` converter orders trade files before depth files—see [[Data Pipeline and Validation]].)
- **On depth increase (`chg < 0`)**: `front_q_qty = front_q_qty.min(new_qty)`.
- **On depth decrease (`chg >= 0`)**: computes `back = prev_qty - front` and `prob = P::prob(front, back)` (representing the fraction of cancellations occurring *behind* the order; `prob = 1.0` if infinite):

$$\text{est\_front} = \text{front} - (1 - p) \cdot \text{chg} + \min(\text{back} - p \cdot \text{chg},\, 0)$$

  and clamps `q.front_q_qty = est_front.min(new_qty)`.

#### Built-in Probability Functions (`Probability`)

| Struct | Python Method (`BacktestAsset`) | Formula $p(\text{front}, \text{back})$ | Notes |
| :--- | :--- | :--- | :--- |
| `PowerProbQueueFunc(n)` | `.power_prob_queue_model(n)` | $\frac{\text{back}^n}{\text{back}^n + \text{front}^n}$ | Scale-invariant ratio of $x^n$ |
| `PowerProbQueueFunc2(n)` | `.power_prob_queue_model2(n)` | $\frac{\text{back}^n}{(\text{back} + \text{front})^n}$ | Convex power tail probability |
| `PowerProbQueueFunc3(n)` | `.power_prob_queue_model3(n)` | $1 - \left(\frac{\text{front}}{\text{front} + \text{back}}\right)^n$ | Used across default Rust examples (`n = 3.0`) |
| `LogProbQueueFunc` | `.log_prob_queue_model()` | $\frac{\ln(1+\text{back})}{\ln(1+\text{back}) + \ln(1+\text{front})}$ | Depends on absolute level size |
| `LogProbQueueFunc2` | `.log_prob_queue_model2()` | $\frac{\ln(1+\text{back})}{\ln(1+\text{back}+\text{front})}$ | **Default** in `BacktestAsset::new()` |

## Level-3 FIFO Queue Model (`L3FIFOQueueModel`)

Used with `L3NoPartialFillExchange` and `L3Local` on Market-By-Order data (e.g., Databento CME MBO):
- Stores per-price `VecDeque<Order>` queues in `bid_queue` and `ask_queue`, tagging each `Order` via `L3OrderSource::MarketFeed` vs `L3OrderSource::Backtest`.
- Indexes live orders in `backtest_orders` and `mkt_feed_orders` maps (`OrderId -> (Side, price_tick)`).
- **Execution triggers**:
  - **Best crossing** (`on_best_bid_update` / `on_best_ask_update`): fills all backtest orders strictly/at or inside the crossed best tick range.
  - **Market feed fill** (`fill_market_feed_order::<DELETE>`): when a market-feed order at `(side, order_price_tick)` is filled (`EXCH_FILL_EVENT`), any backtest orders at better prices and any backtest orders sitting *ahead* of that market-feed order in the `VecDeque` are filled and removed! (`DELETE` const generic is `false` in `L3NoPartialFillExchange` so the subsequent `EXCH_CANCEL_ORDER_EVENT` deletes the market-feed order cleanly.)
- **Modifications**: If `price_tick` changes or `leaves_qty < new_qty`, the order loses FIFO priority and moves to the back of the target queue; size reductions keep queue priority in place.
- **Depth clear (`EXCH_*_DEPTH_CLEAR_EVENT`)**: Clears market-feed orders and expires remaining backtest orders (`Status::Expired`) because queue position history is lost across clear/snapshot boundaries.

## Source Files
- [backtest/proc/nopartialfillexchange.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/proc/nopartialfillexchange.rs)
- [backtest/proc/partialfillexchange.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/proc/partialfillexchange.rs)
- [backtest/proc/l3_nopartialfillexchange.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/proc/l3_nopartialfillexchange.rs)
- [backtest/models/queue.rs](file:///Users/enjo/Downloads/hftbacktest-master/hftbacktest/src/backtest/models/queue.rs)
- [docs/order_fill.rst](file:///Users/enjo/Downloads/hftbacktest-master/docs/order_fill.rst)

## Related Pages
- [[Event Model and Bitflags]] — `TimeInForce`, `OrdType`, `Status`, and `Order.q`
- [[Strategy Patterns and Research Playbook]] — Calibrating queue exponent `n` to match live fills
- [[Glossary and Roadmap]] — Unimplemented `L3PartialFillExchange` status
