from datetime import timedelta

import pytest

from sndesk.broker import CostModel, OrderError, SimulatedBroker
from sndesk.db import Database
from sndesk.marketdata import HistoricalMarketData

from conftest import bars


def make(prices, volume=1_000_000, cash=100_000.0, costs=None):
    df = bars(prices, volume=volume, freq="5min", start="2026-10-30 13:30")
    md = HistoricalMarketData({"XYZ": df}, "5m", clock=df.index[0] + timedelta(minutes=5))
    b = SimulatedBroker(Database(":memory:"), md, costs=costs or CostModel(), starting_cash=cash)
    return b, md, df


def step(md, df, i):
    md.set_clock(df.index[i] + timedelta(minutes=5))


def test_market_buy_fills_with_costs():
    b, md, _ = make([100.0] * 10)
    o = b.place_order("XYZ", "buy", 100)
    assert o.status == "filled" and o.filled_qty == 100
    # half spread 2.5bp + slippage 2bp + small impact -> above 100
    assert 100.04 < o.avg_fill_price < 100.1
    bal = b.get_balance()
    assert bal.commissions == pytest.approx(1.0)
    assert bal.cash == pytest.approx(100_000 - 100 * o.avg_fill_price - 1.0)


def test_no_shorting_and_no_margin():
    b, _, _ = make([100.0] * 10, cash=1_000)
    assert b.place_order("XYZ", "sell", 1).status == "rejected"
    o = b.place_order("XYZ", "buy", 50)  # $5,000 > $1,000 cash
    assert o.status == "rejected" and "no margin" in o.reject_reason


def test_limit_waits_then_fills_and_partial_fills():
    costs = CostModel(max_participation=0.1)
    b, md, df = make([100, 101, 99, 98, 97, 96], volume=500, costs=costs)
    o = b.place_order("XYZ", "buy", 120, "limit", limit_price=98.5)
    assert o.status == "pending"
    step(md, df, 2)            # 99 -> still above limit
    b.process_open_orders()
    assert b.get_order(o.id).status == "pending"
    step(md, df, 3)            # 98 -> fills, max 10% of 500 = 50 shares per bar
    b.process_open_orders()
    o2 = b.get_order(o.id)
    assert o2.status == "partial" and o2.filled_qty == 50 and o2.avg_fill_price <= 98.5
    step(md, df, 4)
    b.process_open_orders()
    step(md, df, 5)
    b.process_open_orders()
    assert b.get_order(o.id).status == "filled"


def test_stop_order_triggers():
    b, md, df = make([100, 100, 100, 100, 94, 93])
    b.place_order("XYZ", "buy", 10)
    o = b.place_order("XYZ", "sell", 10, "stop", stop_price=95)
    assert o.status == "pending"
    step(md, df, 4)
    b.process_open_orders()
    o = b.get_order(o.id)
    assert o.status == "filled" and o.triggered == 1
    assert b.get_positions() == []
    assert b.get_balance().realized_pnl < 0


def test_avg_cost_and_realized_pnl():
    b, md, df = make([100, 100, 110, 110, 120])
    b.place_order("XYZ", "buy", 10)
    step(md, df, 2)
    b.place_order("XYZ", "buy", 10)
    pos = b.get_positions()[0]
    assert pos.qty == 20 and 104 < pos.avg_cost < 106
    step(md, df, 4)
    b.place_order("XYZ", "sell", 5)
    pos = b.get_positions()[0]
    assert pos.qty == 15 and pos.realized_pnl > 0


def test_cancel_and_expire():
    b, _, _ = make([100.0] * 5)
    o = b.place_order("XYZ", "buy", 10, "limit", limit_price=50)
    assert b.cancel_order(o.id).status == "cancelled"
    with pytest.raises(OrderError):
        b.cancel_order(o.id)
    o2 = b.place_order("XYZ", "buy", 10, "limit", limit_price=50)
    o3 = b.place_order("XYZ", "buy", 10, "limit", limit_price=50, tif="gtc")
    assert b.expire_day_orders() == 1
    assert b.get_order(o2.id).status == "expired" and b.get_order(o3.id).status == "pending"


def test_bad_orders_raise():
    b, _, _ = make([100.0] * 5)
    with pytest.raises(OrderError):
        b.place_order("XYZ", "buy", 0)
    with pytest.raises(OrderError):
        b.place_order("XYZ", "buy", 1, "limit")
    with pytest.raises(OrderError):
        b.place_order("XYZ", "hold", 1)


def test_journal_note_created_with_order():
    b, _, _ = make([100.0] * 5)
    o = b.place_order("XYZ", "buy", 1, note="breakout above range", setup="breakout")
    row = b.db.one("SELECT * FROM journal WHERE order_id=?", (o.id,))
    assert row["why"] == "breakout above range" and row["setup"] == "breakout"
