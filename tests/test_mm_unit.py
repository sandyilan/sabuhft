import math
import unittest

from mm.strategy import MarketMaker, NaiveQuoter


class QuoteMathTests(unittest.TestCase):
    def test_first_quote_is_symmetric_around_mid(self) -> None:
        agent = MarketMaker()
        quote = agent.quote(100.0, 0.01)
        self.assertLess(quote.bid, 100.0)
        self.assertGreater(quote.ask, 100.0)
        self.assertGreaterEqual(quote.spread, 0.01)
        self.assertEqual(quote.bid_size, 1.0)
        self.assertEqual(quote.ask_size, 1.0)

    def test_long_inventory_skews_both_quotes_down(self) -> None:
        agent = MarketMaker()
        flat = agent.quote(100.0, 0.01)
        agent.inventory = 4.0
        skewed = agent.quote(100.0, 0.01)
        self.assertLess(skewed.bid, flat.bid)
        self.assertLess(skewed.ask, flat.ask)

    def test_variance_tracks_mid_changes(self) -> None:
        agent = MarketMaker()
        agent.quote(100.0, 0.01)
        agent.quote(100.05, 0.01)
        self.assertGreater(agent.variance, 1e-6)

    def test_baseline_respects_configured_size(self) -> None:
        quote = NaiveQuoter(size=2.0).quote(100.0, 0.01)
        self.assertEqual(quote.bid_size, 2.0)
        self.assertEqual(quote.ask_size, 2.0)

    def test_prices_sit_on_the_tick_grid(self) -> None:
        agent = MarketMaker()
        quote = agent.quote(100.003, 0.01)
        self.assertAlmostEqual(quote.bid / 0.01, round(quote.bid / 0.01), places=6)
        self.assertAlmostEqual(quote.ask / 0.01, round(quote.ask / 0.01), places=6)
        self.assertTrue(math.isfinite(quote.bid))
        self.assertTrue(math.isfinite(quote.ask))
