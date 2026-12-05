# Submission

Submission Header: Problem 3 – Adversarial Market-Making Agent

Candidate Name: SABARISH SANDILYAN

Institution & Roll Identifier: VIT | 23BCE9236

GitHub Repository Link: https://github.com/sandyilan/sabuhft

Target Commit Hash: 4b75672a32000670f942a4312413e2caeb960680

## 1. Problem Definition

A market maker posts a bid and an ask, earns the spread from uninformed flow, and loses when informed flow hits the side that is about to move. Quotes cannot use the next price. Inventory must stay inside a hard cap, the spread must not cross, and a fill id must not execute twice. A fixed one-tick quote warehouses inventory and realizes negative markout.

## 2. Solution Approach with usecase

`make run` rebuilds a 2000-step tape (seed 7), replays it once, and prints the agent against a one-tick baseline that shares the same cap.

The agent sees the current mid and its own past fills. Reservation price is below mid when long and above mid when short. Each side is one tick outside that, plus toxicity measured in ticks and capped at 8. A losing buy raises only buy-side toxicity, so the bid drops and the ask stays tight enough to reduce the position. Toxicity decays 20% per step. At inventory ±8 the adding side is pulled.

Widening both sides also blocks the reducing side. Side-specific toxicity gives up later buys and keeps selling. The 8-tick cap stops one jump from opening a dollar-wide quote. Average spread is 0.052 versus 0.020.

## 3. User Interface Design

Command line only. `make run` prints the tape header and two metric rows. `make test` prints the unittest summary.

## 4. System Architecture & Technical Approach

The latent price is a Gaussian walk, shock standard deviation 0.03, tick 0.01. Each step publishes the mid, then a taker. Informed takers trade toward the next mid. Other takers are coin-flips. Noise crosses only within two ticks of mid. Informed flow crosses only through the next mid. `quote(mid, tick)` takes nothing else.

State is inventory, cash, an EWMA of squared mid changes, and two toxicities in ticks. Each toxicity decays by 0.8 and is capped at 8 ticks, so the same adverse move widens a 0.01 book and a 10-point book by the same number of ticks. Quotes sit on the tick grid and are reset around mid if rounding would cross. Equity is `cash + inventory * mid`. One pass, constant quoting state, Python 3.11+ standard library (verified on CPython 3.12). The sabuHFT crates under `src/` are not on this path.

## 5. Invariants, Concurrency & Edge Conditions

The replay is single-threaded. Tests and `sim.run` enforce bid < ask when both sides are live, spread at least one tick, `|inventory| ≤ 8`, unique fill ids, and cash equal to the signed fills. Equity matches `cash + inventory * last mid`. Markout is applied on the next call and cannot add more than 8 ticks of width. The quote callable has no `informed` or future argument. A zero-size side does not fill, and a 50-lot taker cannot lift more than the quoted size. An adverse buy raises buy toxicity only. On 30 unseen seeds the inventory cap holds, and mean absolute inventory is lower than the fixed-spread book on every seed.

## 6. Empirical Benchmarks & Performance Metrics

CPython 3.12, one core, seed 7, 2000 steps, 640 informed orders. Sharpe is the mean per-step equity change over its sample standard deviation. It is not annualized.

| Book | Equity | Sharpe | Fills | Mean \|q\| | Mean spread | Mean markout |
|---|---:|---:|---:|---:|---:|---:|
| Agent | -2.01 | -0.023 | 812 | 1.13 | 0.052 | -0.00087 |
| Fixed 1-tick | -12.83 | -0.045 | 1294 | 4.15 | 0.020 | -0.00437 |

Seeds 1–20: higher terminal equity on 18 tapes, lower mean absolute inventory on all 20. Seeds 15 and 20 lose where the tight book lands on the right side of the walk. A 20,000-step replay takes ~0.11s on one core (~1.8e5 steps per second). Quoting state is constant-size and does not grow with the tape.

## 7. Trade-Off Analysis & Scalability Limits

Side-specific toxicity and one-lot size cut inventory and informed losses. They also skip noise trades, which is why seeds 15 and 20 lose. The 8-tick cap keeps a single markout from pinning the quote wide; variance is tracked and not put into the price.

Twenty thousand steps take ~0.11s (~1.8e5 steps per second). Quoting state is constant-size and does not grow with the tape. A taker who slices inside the two-tick slack is outside this tape. The same `quote(mid, tick)` can sit on an L2 book.

## 8. AI Assistance Audit Log

Cursor Grok 4.7 was used for initial correction and edge-case improvement (limiting noise fills to two ticks of mid and informed fills to quotes through the next mid). Repository verification, documentation alignment, and benchmark checks were completed with Antigravity.
