"""One-pass exchange simulator. The strategy never receives the future mid."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from mm.strategy import Fill, MarketMaker, Quote
from mm.tape import Step


@dataclass
class StepRecord:
    step: int
    mid: float
    quote: Quote
    equity: float
    inventory: float


@dataclass
class RunResult:
    records: list[StepRecord] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)

    @property
    def terminal_equity(self) -> float:
        if not self.records:
            return 0.0
        return self.records[-1].equity

    def mean_spread(self) -> float:
        live = [r.quote.spread for r in self.records if r.quote.bid_size or r.quote.ask_size]
        if not live:
            return 0.0
        return sum(live) / len(live)

    def mean_abs_inventory(self) -> float:
        if not self.records:
            return 0.0
        return sum(abs(r.inventory) for r in self.records) / len(self.records)

    def sharpe(self) -> float:
        if len(self.records) < 3:
            return 0.0
        changes = [
            self.records[i].equity - self.records[i - 1].equity
            for i in range(1, len(self.records))
        ]
        mean = sum(changes) / len(changes)
        var = sum((c - mean) ** 2 for c in changes) / (len(changes) - 1)
        if var <= 0:
            return 0.0
        return mean / var**0.5


def run(strategy: MarketMaker, steps: list[Step], tick: float) -> RunResult:
    indexes = [step.index for step in steps]
    if len(indexes) != len(set(indexes)):
        raise ValueError("duplicate step index")
    result = RunResult()
    seen: set[str] = set()
    for index, step in enumerate(steps):
        if step.side is not None and step.side not in ("buy", "sell"):
            raise ValueError(f"unknown taker side {step.side!r}")
        if not math.isfinite(step.qty) or step.qty < 0:
            raise ValueError("taker qty must be non-negative")
        quote = strategy.quote(step.mid, tick)
        _check_quote(quote, tick)
        next_mid = steps[index + 1].mid if index + 1 < len(steps) else step.mid
        if _takes(step, quote, next_mid, tick):
            if step.side == "buy":
                qty = min(step.qty, quote.ask_size)
                fill = Fill(f"{step.index}-sell", "sell", quote.ask, qty, step.index)
            else:
                qty = min(step.qty, quote.bid_size)
                fill = Fill(f"{step.index}-buy", "buy", quote.bid, qty, step.index)
            if qty <= 0:
                continue
            _take(strategy, fill, seen)
            result.fills.append(fill)
        if abs(strategy.inventory) > strategy.q_max + 1e-9:
            raise AssertionError(
                f"inventory {strategy.inventory} breached cap {strategy.q_max}"
            )
        result.records.append(
            StepRecord(
                step=step.index,
                mid=step.mid,
                quote=quote,
                equity=strategy.equity(step.mid),
                inventory=strategy.inventory,
            )
        )
    return result


def _take(strategy: MarketMaker, fill: Fill, seen: set[str]) -> None:
    if fill.fill_id in seen:
        raise AssertionError(f"double fill {fill.fill_id}")
    seen.add(fill.fill_id)
    strategy.on_fill(fill)


def _takes(step: Step, quote: Quote, next_mid: float, tick: float) -> bool:
    """Uninformed takers cross a quote within two ticks of mid.

    Informed takers cross only when the quote is at or through the next mid
    they are trading ahead of. A quote pulled past that value is not filled.
    """
    if step.side is None or step.qty <= 0:
        return False
    if step.informed:
        if step.side == "buy":
            return quote.ask_size > 0 and quote.ask <= next_mid + 1e-12
        return quote.bid_size > 0 and quote.bid >= next_mid - 1e-12
    slack = 2.0 * tick
    if step.side == "buy":
        return quote.ask_size > 0 and quote.ask <= step.mid + slack + 1e-12
    return quote.bid_size > 0 and quote.bid >= step.mid - slack - 1e-12


def _check_quote(quote: Quote, tick: float) -> None:
    if quote.bid_size < 0 or quote.ask_size < 0:
        raise AssertionError("negative quote size")
    if quote.bid_size > 0 and quote.ask_size > 0 and quote.bid >= quote.ask:
        raise AssertionError(f"crossed quote {quote.bid} >= {quote.ask}")
    if quote.bid_size > 0 and quote.ask_size == 0 and quote.ask <= quote.bid:
        raise AssertionError("ask collapsed through the bid")
    if quote.spread + 1e-12 < tick and quote.bid_size > 0 and quote.ask_size > 0:
        raise AssertionError("spread tighter than one tick")
