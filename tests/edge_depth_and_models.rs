//! Edge cases for an empty book, a deleted level, fee sides, and queue probability.

use hftbacktest::backtest::assettype::{AssetType, InverseAsset, LinearAsset};
use hftbacktest::backtest::models::{
    CommonFees, ConstantLatency, FeeModel, LatencyModel, PowerProbQueueFunc, Probability,
    TradingValueFeeModel,
};
use hftbacktest::depth::{HashMapMarketDepth, L2MarketDepth, MarketDepth, INVALID_MAX, INVALID_MIN};
use hftbacktest::prelude::{OrdType, Order, Side, TimeInForce};

#[test]
fn empty_book_has_no_best_prices() {
    let depth = HashMapMarketDepth::new(0.01, 1.0);
    assert!(depth.best_bid().is_nan());
    assert!(depth.best_ask().is_nan());
    assert_eq!(depth.best_bid_tick(), INVALID_MIN);
    assert_eq!(depth.best_ask_tick(), INVALID_MAX);
    assert_eq!(depth.best_bid_qty(), 0.0);
    assert_eq!(depth.best_ask_qty(), 0.0);
    assert_eq!(depth.bid_qty_at_tick(10_000), 0.0);
}

#[test]
fn zero_quantity_does_not_create_a_level_and_delete_falls_through() {
    let mut depth = HashMapMarketDepth::new(0.01, 1.0);
    depth.update_bid_depth(100.0, 0.0, 1);
    assert_eq!(depth.best_bid_tick(), INVALID_MIN);

    depth.update_bid_depth(100.0, 5.0, 2);
    depth.update_bid_depth(99.0, 4.0, 3);
    assert_eq!(depth.best_bid(), 100.0);
    assert_eq!(depth.best_bid_qty(), 5.0);

    depth.update_bid_depth(100.0, 0.0, 4);
    assert_eq!(depth.best_bid(), 99.0);
    assert_eq!(depth.best_bid_qty(), 4.0);
    assert_eq!(depth.bid_qty_at_tick(10_000), 0.0);
}

#[test]
fn crossing_bid_walks_the_ask_above_it() {
    let mut depth = HashMapMarketDepth::new(0.01, 1.0);
    depth.update_ask_depth(100.0, 3.0, 1);
    depth.update_ask_depth(101.0, 2.0, 2);
    depth.update_bid_depth(100.0, 1.0, 3);
    assert!(depth.best_bid() < depth.best_ask());
    assert_eq!(depth.best_ask(), 101.0);
}

#[test]
fn maker_and_taker_fees_use_the_matching_rate() {
    let model = TradingValueFeeModel::new(CommonFees::new(0.0002, 0.0005));
    let mut order = Order::new(
        1,
        10_000,
        0.01,
        1.0,
        Side::Buy,
        OrdType::Limit,
        TimeInForce::GTC,
    );
    order.maker = true;
    assert!((model.amount(&order, 1_000.0) - 0.2).abs() < 1e-12);
    order.maker = false;
    assert!((model.amount(&order, 1_000.0) - 0.5).abs() < 1e-12);
}

#[test]
fn negative_entry_latency_is_preserved_as_a_rejection_signal() {
    let mut latency = ConstantLatency::new(-250, 100);
    let order = Order::new(
        1,
        10_000,
        0.01,
        1.0,
        Side::Sell,
        OrdType::Limit,
        TimeInForce::GTC,
    );
    assert_eq!(latency.entry(1_000, &order), -250);
    assert_eq!(latency.response(1_000, &order), 100);
}

#[test]
fn queue_probability_is_bounded_and_symmetric() {
    let model = PowerProbQueueFunc::new(1.0);
    assert!((model.prob(0.0, 5.0) - 1.0).abs() < 1e-12);
    assert!((model.prob(5.0, 0.0) - 0.0).abs() < 1e-12);
    assert!((model.prob(2.0, 2.0) - 0.5).abs() < 1e-12);
    let p = model.prob(1.0, 3.0);
    assert!(p > 0.5 && p < 1.0);
}

#[test]
fn linear_and_inverse_equity_use_opposite_notional_signs() {
    let linear = LinearAsset::new(1.0);
    let inverse = InverseAsset::new(1.0);
    assert!((linear.amount(100.0, 2.0) - 200.0).abs() < 1e-12);
    assert!((inverse.amount(100.0, 2.0) - 0.02).abs() < 1e-12);
    assert!((linear.equity(100.0, 10.0, 2.0, 1.0) - 209.0).abs() < 1e-12);
    assert!((inverse.equity(100.0, 10.0, 2.0, 1.0) - (-10.0 - 0.02 - 1.0)).abs() < 1e-12);
}
