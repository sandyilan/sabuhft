import importlib.metadata
import os
import tempfile
import unittest

import numpy as np
from numba import njit

import hftbacktest
from hftbacktest import (
    ALL_ASSETS,
    BUY,
    BUY_EVENT,
    CANCELED,
    DEPTH_EVENT,
    EXCH_EVENT,
    FILLED,
    GTX,
    LIMIT,
    LOCAL_EVENT,
    NEW,
    SELL,
    SELL_EVENT,
    TRADE_EVENT,
    BacktestAsset,
    HashMapMarketDepthBacktest,
    ROIVectorMarketDepthBacktest,
    Recorder,
    event_dtype,
)
from hftbacktest.data import (
    correct_event_order,
    correct_local_timestamp,
    validate_event_order,
)
from hftbacktest.stats import LinearAssetRecord


def _make_lifecycle_events() -> np.ndarray:
    t0 = 1_700_000_000_000_000_000
    rows = [
        # t0: initial BBO 100.0 x 101.0
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0, t0 + 100, 100.0, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 50, t0 + 150, 101.0, 5.0, 0, 0, 0.0),
        # t0 + 2s: sell trade through 100.0 -> fills resting bid at 100.0 and lowers best bid
        (EXCH_EVENT | LOCAL_EVENT | TRADE_EVENT | SELL_EVENT, t0 + 2_000_000_000, t0 + 2_000_000_100, 99.9, 2.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 2_000_000_010, t0 + 2_000_000_110, 100.0, 0.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 2_000_000_020, t0 + 2_000_000_120, 99.0, 5.0, 0, 0, 0.0),
        # t0 + 5s: tail market heartbeat so elapse calls do not hit EOF early
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 5_000_000_000, t0 + 5_000_000_100, 101.5, 5.0, 0, 0, 0.0),
    ]
    return np.array(rows, dtype=event_dtype)


def _make_stats_events() -> np.ndarray:
    t0 = 1_700_000_000_000_000_000
    rows = [
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0, t0 + 100, 100.0, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 50, t0 + 150, 101.0, 5.0, 0, 0, 0.0),
        # t0 + 2s: fill resting buy at 100.0
        (EXCH_EVENT | LOCAL_EVENT | TRADE_EVENT | SELL_EVENT, t0 + 2_000_000_000, t0 + 2_000_000_100, 99.9, 2.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 2_000_000_010, t0 + 2_000_000_110, 100.0, 0.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 2_000_000_020, t0 + 2_000_000_120, 99.0, 5.0, 0, 0, 0.0),
        # t0 + 3s..7s: mid-price movement across seconds (including a small drawdown)
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 3_000_000_000, t0 + 3_000_000_100, 100.5, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 3_000_000_010, t0 + 3_000_000_110, 101.5, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 4_000_000_000, t0 + 4_000_000_100, 101.0, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 4_000_000_010, t0 + 4_000_000_110, 102.0, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 5_000_000_000, t0 + 5_000_000_100, 99.0, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 5_000_000_010, t0 + 5_000_000_110, 99.5, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, t0 + 6_000_000_000, t0 + 6_000_000_100, 101.2, 5.0, 0, 0, 0.0),
        (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, t0 + 8_000_000_000, t0 + 8_000_000_100, 102.2, 5.0, 0, 0, 0.0),
    ]
    return np.array(rows, dtype=event_dtype)


@njit
def _run_order_lifecycle(hbt):
    # Advance 1s so initial BBO is populated
    if hbt.elapse(1_000_000_000) != 0:
        return (False, 0.0, 0, 0, 0.0, 0.0, 0.0, 0, -1, 0)

    depth = hbt.depth(0)
    if abs(depth.best_bid - 100.0) > 1e-12 or abs(depth.best_ask - 101.0) > 1e-12:
        return (False, 0.0, 0, 0, 0.0, 0.0, 0.0, 0, -1, 0)

    # Submit GTX buy order at best_bid (100.0) and wait for ack
    if hbt.submit_buy_order(0, 1, 100.0, 1.0, GTX, LIMIT, True) != 0:
        return (False, 0.0, 0, 0, 0.0, 0.0, 0.0, 0, -1, 0)

    # Submit GTX sell order at 102.0 and wait for ack
    if hbt.submit_sell_order(0, 2, 102.0, 1.0, GTX, LIMIT, True) != 0:
        return (False, 0.0, 0, 0, 0.0, 0.0, 0.0, 0, -1, 0)

    orders = hbt.orders(0)
    buy_order = orders.get(1)
    sell_order = orders.get(2)
    if buy_order is None or sell_order is None:
        return (False, 0.0, 0, 0, 0.0, 0.0, 0.0, 0, -1, 0)

    tick_size_val = buy_order.tick_size
    price_tick_val = buy_order.price_tick
    buy_status_before = buy_order.status
    sell_side_val = sell_order.side
    if buy_status_before != NEW or buy_order.side != BUY or sell_side_val != SELL:
        return (False, tick_size_val, price_tick_val, 0, 0.0, 0.0, 0.0, 0, -1, sell_side_val)

    # Elapse 2s across the trade/depth update so buy order #1 fills
    if hbt.elapse(2_000_000_000) != 0:
        return (False, tick_size_val, price_tick_val, 0, 0.0, 0.0, 0.0, 0, -1, sell_side_val)

    orders = hbt.orders(0)
    buy_order = orders.get(1)
    if buy_order is None or buy_order.status != FILLED or abs(buy_order.exec_qty - 1.0) > 1e-12:
        return (False, tick_size_val, price_tick_val, 0, 0.0, 0.0, 0.0, 0, -1, sell_side_val)

    sv = hbt.state_values(0)
    pos = sv.position
    bal = sv.balance
    fee = sv.fee
    num_trades = sv.num_trades

    # Cancel resting sell order #2 and verify CANCELED + cleanup
    if hbt.cancel(0, 2, True) != 0:
        return (False, tick_size_val, price_tick_val, num_trades, pos, bal, fee, 0, -1, sell_side_val)

    sell_order = hbt.orders(0).get(2)
    if sell_order is None or sell_order.status != CANCELED:
        return (False, tick_size_val, price_tick_val, num_trades, pos, bal, fee, 0, -1, sell_side_val)

    hbt.clear_inactive_orders(ALL_ASSETS)
    remaining_orders = len(hbt.orders(0))
    return (
        True,
        tick_size_val,
        price_tick_val,
        num_trades,
        pos,
        bal,
        fee,
        remaining_orders,
        buy_order.status,
        sell_side_val,
    )


@njit
def _run_with_recorder(hbt, rec):
    if hbt.elapse(500_000_000) != 0:
        return False
    rec.record(hbt)

    if hbt.submit_buy_order(0, 1, 100.0, 1.0, GTX, LIMIT, True) != 0:
        return False
    rec.record(hbt)

    for _ in range(6):
        if hbt.elapse(1_000_000_000) != 0:
            break
        rec.record(hbt)
    return True


class TestSabuHFTSynthetic(unittest.TestCase):
    def test_package_metadata_and_version(self):
        self.assertEqual(hftbacktest.__version__, '2.4.4')
        self.assertEqual(importlib.metadata.version('sabuhft'), '2.4.4')
        self.assertIs(hftbacktest.LIVE_FEATURE, False)

    def test_order_tick_size_and_lifecycle_hashmap_ndarray(self):
        events = _make_lifecycle_events()
        asset = (
            BacktestAsset()
            .linear_asset(1.0)
            .data(events)
            .no_partial_fill_exchange()
            .constant_order_latency(100, 100)
            .risk_adverse_queue_model()
            .trading_value_fee_model(-0.0002, 0.0007)
            .tick_size(0.1)
            .lot_size(1.0)
            .last_trades_capacity(128)
        )
        hbt = HashMapMarketDepthBacktest([asset])
        try:
            ok, tick_sz, px_tick, n_trades, pos, bal, fee, rem, status, sell_side = _run_order_lifecycle(hbt)
            self.assertTrue(ok)
            self.assertAlmostEqual(tick_sz, 0.1, places=12)
            self.assertEqual(px_tick, 1000)
            self.assertEqual(n_trades, 1)
            self.assertAlmostEqual(pos, 1.0, places=12)
            self.assertAlmostEqual(bal, -100.0, places=12)
            self.assertAlmostEqual(fee, -0.02, places=12)
            self.assertEqual(rem, 0)
            self.assertEqual(status, FILLED)
            self.assertEqual(sell_side, SELL)
        finally:
            hbt.close()

    def test_order_tick_size_and_lifecycle_roivec_npz(self):
        events = _make_lifecycle_events()
        with tempfile.TemporaryDirectory() as tmpdir:
            npz_path = os.path.join(tmpdir, 'feed.npz')
            np.savez_compressed(npz_path, data=events)

            asset = (
                BacktestAsset()
                .linear_asset(1.0)
                .data([npz_path])
                .no_partial_fill_exchange()
                .constant_order_latency(100, 100)
                .risk_adverse_queue_model()
                .trading_value_fee_model(-0.0002, 0.0007)
                .tick_size(0.1)
                .lot_size(1.0)
                .roi_lb(90.0)
                .roi_ub(110.0)
            )
            hbt = ROIVectorMarketDepthBacktest([asset])
            try:
                ok, tick_sz, px_tick, n_trades, pos, bal, fee, rem, status, sell_side = _run_order_lifecycle(hbt)
                self.assertTrue(ok)
                self.assertAlmostEqual(tick_sz, 0.1, places=12)
                self.assertEqual(px_tick, 1000)
                self.assertEqual(n_trades, 1)
                self.assertAlmostEqual(pos, 1.0, places=12)
                self.assertAlmostEqual(bal, -100.0, places=12)
                self.assertAlmostEqual(fee, -0.02, places=12)
                self.assertEqual(rem, 0)
                self.assertEqual(status, FILLED)
                self.assertEqual(sell_side, SELL)
            finally:
                hbt.close()

    def test_recorder_and_linear_asset_stats(self):
        events = _make_stats_events()
        asset = (
            BacktestAsset()
            .linear_asset(1.0)
            .data(events)
            .no_partial_fill_exchange()
            .constant_order_latency(100, 100)
            .risk_adverse_queue_model()
            .trading_value_fee_model(-0.0002, 0.0007)
            .tick_size(0.1)
            .lot_size(1.0)
        )
        recorder = Recorder(1, 32)
        hbt = HashMapMarketDepthBacktest([asset])
        try:
            self.assertTrue(_run_with_recorder(hbt, recorder.recorder))
        finally:
            hbt.close()

        records = recorder.get(0)
        self.assertGreaterEqual(len(records), 7)
        self.assertAlmostEqual(records[-1]['position'], 1.0, places=12)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_npz = os.path.join(tmpdir, 'records.npz')
            recorder.to_npz(out_npz)
            loaded = np.load(out_npz)
            self.assertIn('0', loaded)
            np.testing.assert_array_equal(loaded['0'], records)

        stats = LinearAssetRecord(records).resample('1s').stats(book_size=1000.0)
        summary = stats.summary()
        self.assertEqual(len(summary), 1)
        self.assertIn('SR', summary.columns)
        self.assertIn('Return', summary.columns)
        self.assertTrue(np.isfinite(summary['Return'][0]))

    def test_data_validation_and_correction(self):
        base = 1_700_000_000_000_000_000
        neg_latency = np.array(
            [
                (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, base + 1000, base + 500, 100.0, 1.0, 0, 0, 0.0),
                (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, base + 2000, base + 2100, 101.0, 1.0, 0, 0, 0.0),
            ],
            dtype=event_dtype,
        )
        corrected_ts = correct_local_timestamp(neg_latency.copy(), 100)
        self.assertTrue(np.all(corrected_ts['local_ts'] >= corrected_ts['exch_ts']))
        self.assertEqual(int(corrected_ts[0]['local_ts'] - corrected_ts[0]['exch_ts']), 100)

        out_of_order = np.array(
            [
                (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT, base + 2000, base + 2100, 100.0, 1.0, 0, 0, 0.0),
                (EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT, base + 1000, base + 2200, 101.0, 1.0, 0, 0, 0.0),
            ],
            dtype=event_dtype,
        )
        with self.assertRaises(ValueError):
            validate_event_order(out_of_order)

        fixed = correct_event_order(
            out_of_order,
            np.argsort(out_of_order['exch_ts']),
            np.argsort(out_of_order['local_ts']),
        )
        validate_event_order(fixed)
        self.assertEqual(len(fixed), 3)

        raw_out_of_order = np.array(
            [
                (DEPTH_EVENT | BUY_EVENT, base + 2000, base + 2100, 100.0, 1.0, 0, 0, 0.0),
                (DEPTH_EVENT | SELL_EVENT, base + 1000, base + 2200, 101.0, 1.0, 0, 0, 0.0),
            ],
            dtype=event_dtype,
        )
        fixed_raw = correct_event_order(
            raw_out_of_order,
            np.argsort(raw_out_of_order['exch_ts']),
            np.argsort(raw_out_of_order['local_ts']),
        )
        validate_event_order(fixed_raw)
        self.assertEqual(len(fixed_raw), 3)

        empty = np.zeros(0, dtype=event_dtype)
        fixed_empty = correct_event_order(
            empty,
            np.argsort(empty['exch_ts']),
            np.argsort(empty['local_ts']),
        )
        self.assertEqual(len(fixed_empty), 0)
