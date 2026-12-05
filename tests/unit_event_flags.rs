//! Unit tests for the 64-byte feed event and its bitflag matcher.

use hftbacktest::prelude::{
    Event, BUY_EVENT, DEPTH_EVENT, EXCH_EVENT, LOCAL_BID_DEPTH_CLEAR_EVENT, LOCAL_BID_DEPTH_EVENT,
    LOCAL_BUY_TRADE_EVENT, LOCAL_EVENT, SELL_EVENT, TRADE_EVENT,
};

fn event(ev: u64) -> Event {
    Event {
        ev,
        exch_ts: 0,
        local_ts: 0,
        px: 0.0,
        qty: 0.0,
        order_id: 0,
        ival: 0,
        fval: 0.0,
    }
}

#[test]
fn event_record_is_one_cache_line() {
    assert_eq!(std::mem::size_of::<Event>(), 64);
    assert_eq!(std::mem::align_of::<Event>(), 64);
}

#[test]
fn event_is_matches_full_flag_set_only() {
    let depth = event(LOCAL_BID_DEPTH_EVENT);
    assert!(depth.is(LOCAL_EVENT));
    assert!(depth.is(DEPTH_EVENT | BUY_EVENT | LOCAL_EVENT));
    assert!(!depth.is(LOCAL_BUY_TRADE_EVENT));
    assert!(!depth.is(EXCH_EVENT));

    let clear = event(LOCAL_BID_DEPTH_CLEAR_EVENT | (1 << 20));
    assert!(clear.is(LOCAL_BID_DEPTH_CLEAR_EVENT));
    assert!(!clear.is(LOCAL_BID_DEPTH_EVENT));
    assert!(!clear.is(LOCAL_BUY_TRADE_EVENT));
}

#[test]
fn trade_and_depth_kinds_do_not_alias() {
    let trade = event(LOCAL_EVENT | BUY_EVENT | TRADE_EVENT);
    assert!(trade.is(LOCAL_BUY_TRADE_EVENT));
    assert!(!trade.is(LOCAL_BID_DEPTH_EVENT));
    assert!(!trade.is(SELL_EVENT));
}
