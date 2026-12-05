//! Invariants of the dual-timeline replay: time only moves forward, each
//! processor sees only its own flag, and recorded feed latency stays causal.

use hftbacktest::backtest::assettype::LinearAsset;
use hftbacktest::backtest::data::Data;
use hftbacktest::backtest::models::{
    CommonFees, ConstantLatency, PowerProbQueueFunc3, ProbQueueModel, TradingValueFeeModel,
};
use hftbacktest::backtest::{Backtest, DataSource, ExchangeKind, L2AssetBuilder};
use hftbacktest::depth::{HashMapMarketDepth, MarketDepth};
use hftbacktest::prelude::{
    Bot, ElapseResult, Event, BUY_EVENT, DEPTH_EVENT, EXCH_EVENT, LOCAL_EVENT, SELL_EVENT,
};

fn ev(flags: u64, exch_ts: i64, local_ts: i64, px: f64, qty: f64) -> Event {
    Event {
        ev: flags,
        exch_ts,
        local_ts,
        px,
        qty,
        order_id: 0,
        ival: 0,
        fval: 0.0,
    }
}

fn backtest(events: &[Event]) -> Backtest<HashMapMarketDepth> {
    let data = Data::from_data(events);
    Backtest::builder()
        .add_asset(
            L2AssetBuilder::default()
                .data(vec![DataSource::Data(data)])
                .latency_model(ConstantLatency::new(50, 50))
                .asset_type(LinearAsset::new(1.0))
                .fee_model(TradingValueFeeModel::new(CommonFees::new(0.0, 0.0)))
                .queue_model(ProbQueueModel::new(PowerProbQueueFunc3::new(3.0)))
                .exchange(ExchangeKind::NoPartialFillExchange)
                .depth(|| HashMapMarketDepth::new(0.01, 1.0))
                .build()
                .expect("asset"),
        )
        .build()
        .expect("backtest")
}

#[test]
fn clock_is_monotonic_and_skips_events_the_other_side_cannot_see() {
    let mut hbt = backtest(&[
        ev(EXCH_EVENT | LOCAL_EVENT, 0, 0, 0.0, 0.0),
        ev(EXCH_EVENT | LOCAL_EVENT, 1, 1, 0.0, 0.0),
        ev(EXCH_EVENT, 3, 4, 0.0, 0.0),
        ev(LOCAL_EVENT, 3, 4, 0.0, 0.0),
    ]);

    assert_eq!(hbt.elapse_bt(1).unwrap(), ElapseResult::Ok);
    assert_eq!(hbt.current_timestamp(), 1);

    assert_eq!(hbt.elapse_bt(1).unwrap(), ElapseResult::Ok);
    assert_eq!(hbt.current_timestamp(), 2);

    assert_eq!(hbt.elapse_bt(1).unwrap(), ElapseResult::Ok);
    assert_eq!(hbt.current_timestamp(), 3);

    let mut previous = hbt.current_timestamp();
    let end = hbt.elapse_bt(1_000).unwrap();
    assert_eq!(end, ElapseResult::EndOfData);
    assert!(hbt.current_timestamp() >= previous);
    previous = hbt.current_timestamp();
    let _ = hbt.elapse_bt(1).unwrap();
    assert!(hbt.current_timestamp() >= previous);
}

#[test]
fn local_book_updates_at_local_time_and_feed_latency_stays_non_negative() {
    let mut hbt = backtest(&[
        ev(
            EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT,
            1_000,
            1_500,
            100.0,
            5.0,
        ),
        ev(
            EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | SELL_EVENT,
            1_010,
            1_520,
            101.0,
            4.0,
        ),
        ev(
            EXCH_EVENT | LOCAL_EVENT | DEPTH_EVENT | BUY_EVENT,
            5_000,
            5_400,
            100.0,
            5.0,
        ),
    ]);

    hbt.elapse_bt(0).unwrap();
    assert_eq!(hbt.current_timestamp(), 1_000);
    assert!(hbt.depth(0).best_bid().is_nan());

    hbt.elapse_bt(400).unwrap();
    assert_eq!(hbt.current_timestamp(), 1_400);
    assert!(hbt.depth(0).best_bid().is_nan());

    hbt.elapse_bt(200).unwrap();
    assert_eq!(hbt.depth(0).best_bid(), 100.0);
    assert_eq!(hbt.depth(0).best_ask(), 101.0);
    assert!(hbt.depth(0).best_bid() < hbt.depth(0).best_ask());

    let (exch_ts, local_ts) = hbt.feed_latency(0).expect("feed latency");
    assert!(local_ts >= exch_ts);
    assert_eq!(local_ts - exch_ts, 510);
    assert_eq!(hbt.position(0), 0.0);
    assert_eq!(hbt.num_assets(), 1);
}
