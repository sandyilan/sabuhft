import os
import tempfile
import unittest
import numpy as np

from numba import njit

from hftbacktest import (
    BacktestAsset,
    HashMapMarketDepthBacktest,
    ALL_ASSETS, ROIVectorMarketDepthBacktest,
    EXCH_EVENT,
    LOCAL_EVENT,
    DEPTH_EVENT,
    TRADE_EVENT,
    BUY_EVENT,
    SELL_EVENT,
    event_dtype,
)


@njit
def test_run(hbt):
    order_id = 0
    while hbt.elapse(10_000_000_000) == 0:
        current_timestamp = hbt.current_timestamp
        depth = hbt.depth(0)
        best_bid = depth.best_bid
        best_ask = depth.best_ask

        # trades = hbt.last_trades(0)
        #
        # i = 0
        # for trade in trades:
        #     print(trade.local_ts, trade.px, trade.qty)
        #     i += 1
        #     if i > 5:
        #         break

        hbt.clear_last_trades(ALL_ASSETS)

        cnt = 0
        orders = hbt.orders(0)
        values = orders.values()
        while True:
            order = values.next()
            if order is None:
                break
            cnt += 1
            print(order.order_id, order.side, order.price_tick, order.qty)

        hbt.clear_inactive_orders(ALL_ASSETS)

        if cnt <= 2:
            hbt.submit_buy_order(0, order_id, best_bid, 1, 1, 0, False)
            order_id += 1
            hbt.submit_sell_order(0, order_id, best_ask, 1, 1, 0, False)
            order_id += 1

        print(current_timestamp, best_bid, best_ask)


def _build_synthetic_data() -> np.ndarray:
    t0 = 1_700_000_000_000_000_000
    rows = []
    for step in range(9):
        ts = t0 + step * 5_000_000_000
        rows.append((
            EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT,
            ts,
            ts + 100,
            0.50,
            10.0,
            0,
            0,
            0.0,
        ))
        rows.append((
            EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT,
            ts + 50,
            ts + 150,
            0.51,
            10.0,
            0,
            0,
            0.0,
        ))
        if step > 0:
            rows.append((
                EXCH_EVENT | LOCAL_EVENT | TRADE_EVENT | SELL_EVENT,
                ts + 250,
                ts + 350,
                0.50,
                1.0,
                0,
                0,
                0.0,
            ))
    return np.array(rows, dtype=event_dtype)


class TestPySabuHFT(unittest.TestCase):
    def setUp(self) -> None:
        pass

    def test_run_backtest(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            data_path = 'tmp_20240501.npz'
            if not os.path.exists(data_path):
                data_path = os.path.join(tmpdir, 'tmp_20240501.npz')
                np.savez_compressed(data_path, data=_build_synthetic_data())

            arr = np.load(data_path)['data']
            self.assertGreater(len(arr), 0)

            asset = (
                BacktestAsset()
                    .linear_asset(1.0)
                    .data([data_path])
                    .no_partial_fill_exchange()
                    .constant_order_latency(100, 100)
                    .power_prob_queue_model3(3.0)
                    .tick_size(0.000001)
                    .lot_size(1.0)
                    .last_trades_capacity(1000)
                    .roi_lb(0.0)
                    .roi_ub(1.0)
            )

            # hbt = HashMapMarketDepthMultiAssetMultiExchangeBacktest([asset])
            hbt = ROIVectorMarketDepthBacktest([asset])
            try:
                test_run(hbt)
                self.assertGreater(hbt.current_timestamp, 0)
            finally:
                hbt.close()
