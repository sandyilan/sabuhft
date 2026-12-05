import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from mm.sim import run
from mm.strategy import Fill, MarketMaker
from mm.tape import Step, generate, load, save


class EdgeTests(unittest.TestCase):
    def test_inventory_cap_pulls_the_adding_side(self) -> None:
        agent = MarketMaker(q_max=2)
        agent.inventory = 2.0
        quote = agent.quote(50.0, 0.01)
        self.assertEqual(quote.bid_size, 0.0)
        self.assertGreater(quote.ask_size, 0.0)
        agent.inventory = -2.0
        quote = agent.quote(50.0, 0.01)
        self.assertEqual(quote.ask_size, 0.0)
        self.assertGreater(quote.bid_size, 0.0)

    def test_no_size_means_the_aggressor_cannot_fill(self) -> None:
        agent = MarketMaker(q_max=1)
        agent.inventory = 1.0
        steps = [Step(0, 100.0, "sell", 5.0, True)]
        result = run(agent, steps, 0.01)
        self.assertEqual(result.fills, [])
        self.assertEqual(agent.inventory, 1.0)

    def test_zero_qty_and_missing_side_do_not_trade(self) -> None:
        agent = MarketMaker()
        steps = [
            Step(0, 100.0, None, 0.0, False),
            Step(1, 100.0, "buy", 0.0, False),
        ]
        result = run(agent, steps, 0.01)
        self.assertEqual(result.fills, [])
        self.assertEqual(agent.cash, 0.0)

    def test_reject_bad_market_inputs(self) -> None:
        agent = MarketMaker()
        with self.assertRaises(ValueError):
            agent.quote(100.0, 0.0)
        with self.assertRaises(ValueError):
            agent.on_fill(Fill("x", "buy", 100.0, -1.0, 0))
        with self.assertRaises(ValueError):
            agent.on_fill(Fill("x", "buy", 100.0, 0.0, 0))

    def test_zero_qty_fill_does_not_widen_the_quote(self) -> None:
        agent = MarketMaker()
        before = agent.quote(100.0, 0.01)
        with self.assertRaises(ValueError):
            agent.on_fill(Fill("z", "buy", before.bid, 0.0, 0))
        after = agent.quote(99.0, 0.01)
        self.assertEqual(agent.buy_tox, 0.0)
        self.assertEqual(agent.inventory, 0.0)
        self.assertAlmostEqual(after.spread, before.spread, places=9)

    def test_unknown_taker_side_is_rejected(self) -> None:
        agent = MarketMaker()
        steps = [Step(0, 100.0, "nope", 1.0, False)]
        with self.assertRaises(ValueError):
            run(agent, steps, 0.01)
        self.assertEqual(agent.inventory, 0.0)
        self.assertEqual(agent.cash, 0.0)

    def test_duplicate_step_index_is_rejected(self) -> None:
        steps = [
            Step(1, 100.0, "buy", 1.0, False),
            Step(1, 100.0, "sell", 1.0, False),
        ]
        with self.assertRaises(ValueError):
            run(MarketMaker(), steps, 0.01)

    def test_saved_tape_records_the_seed_and_rejects_a_string_flag(self) -> None:
        tick, steps = generate(n=4, seed=3)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "tape.json"
            save(path, tick, steps, seed=3)
            self.assertEqual(json.loads(path.read_text())["seed"], 3)
            loaded_tick, loaded = load(path)
            self.assertEqual(loaded_tick, tick)
            self.assertEqual(loaded, steps)
            payload = json.loads(path.read_text())
            payload["steps"][0]["informed"] = "false"
            path.write_text(json.dumps(payload))
            with self.assertRaises(ValueError):
                load(path)

    def test_fill_cannot_breach_inventory_cap(self) -> None:
        agent = MarketMaker(q_max=1)
        agent.inventory = 1.0
        with self.assertRaises(ValueError):
            agent.on_fill(Fill("cap", "buy", 100.0, 1.0, 0))
        self.assertEqual(agent.inventory, 1.0)
        self.assertEqual(agent.cash, 0.0)

    def test_fill_cannot_exceed_quoted_size(self) -> None:
        agent = MarketMaker()
        steps = [Step(0, 100.0, "buy", 50.0, False)]
        result = run(agent, steps, 0.01)
        self.assertEqual(len(result.fills), 1)
        self.assertLessEqual(result.fills[0].qty, 2.0)
        self.assertGreaterEqual(agent.inventory, -2.0)
