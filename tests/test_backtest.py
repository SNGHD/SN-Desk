import numpy as np
import pandas as pd
import pytest

from sndesk.backtest import BacktestEngine, BuyAndHold, Strategy, raw_from_split_adjusted
from sndesk.broker import CostModel
from sndesk.marketdata.base import MarketData, normalize_bars

from conftest import bars


class FrameMD(MarketData):
    name = "frames"

    def __init__(self, frames, split_adjusted=True):
        self.frames = frames
        self.split_adjusted = split_adjusted

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        df = self.frames[symbol.upper()]
        if start is not None:
            df = df[df.index >= pd.Timestamp(start, tz="UTC") - pd.Timedelta(days=1)]
        return normalize_bars(df)


def test_raw_from_split_adjusted():
    # split-adjusted series of a stock that did a 2:1 split on day 3 (raw 100,100 -> 50,50)
    df = bars([50.0, 50.0, 50.0, 50.0], splits=[0, 0, 2.0, 0], dividends=0.0)
    raw = raw_from_split_adjusted(df)
    assert list(raw["close"].round(6)) == [100.0, 100.0, 50.0, 50.0]
    assert list(raw["adj_factor"]) == [2.0, 2.0, 1.0, 1.0]


def test_split_does_not_change_equity_and_dividend_is_paid():
    n = 30
    adj = [50.0] * n
    splits = [0.0] * n
    splits[15] = 2.0
    divs = [0.0] * n
    divs[20] = 0.5
    stock = bars(adj, start="2024-01-02", splits=splits, dividends=divs)
    spy = bars([400.0] * n, start="2024-01-02", splits=0.0, dividends=0.0)
    md = FrameMD({"XYZ": stock, "SPY": spy})
    costs = CostModel(commission_per_share=0, commission_min=0, spread_bps=0, slippage_bps=0, impact_bps=0)
    eng = BacktestEngine(md, "2024-01-02", "2024-02-28", universe=["XYZ"], costs=costs, initial_cash=10_000, warmup_days=0)
    res = eng.run(BuyAndHold())
    buy = res.trades[res.trades["side"] == "buy"].iloc[0]
    assert buy["price"] == pytest.approx(100.0)       # raw price before the split
    split = res.trades[res.trades["side"] == "split"]
    assert len(split) == 1
    shares = buy["qty"] * 2
    div = res.trades[res.trades["side"] == "dividend"].iloc[0]
    assert div["qty"] == pytest.approx(shares)
    eq = res.equity
    # equity flat through the split, then up by the dividend
    assert eq.iloc[16] == pytest.approx(eq.iloc[14])
    assert eq.iloc[-1] == pytest.approx(eq.iloc[14] + shares * 0.5)


class Peek(Strategy):
    """Records what it can see; orders fill next day at the open."""
    def on_bar(self, ctx):
        h = ctx.history("XYZ")
        assert h.index[-1] <= ctx.today
        self.params.setdefault("seen", []).append((ctx.today, h.index[-1]))
        if ctx.i == 0:
            ctx.order("XYZ", 10)


def test_no_lookahead_and_next_open_fill():
    prices = list(np.linspace(100, 130, 20))
    stock = bars(prices, splits=0.0, dividends=0.0)
    stock["open"] = stock["close"] - 1
    md = FrameMD({"XYZ": stock, "SPY": bars([400.0] * 20, splits=0.0, dividends=0.0)})
    costs = CostModel(commission_per_share=0, commission_min=0, spread_bps=0, slippage_bps=0, impact_bps=0)
    res = BacktestEngine(md, "2024-01-02", "2024-02-01", universe=["XYZ"], costs=costs, warmup_days=0).run(Peek())
    t = res.trades.iloc[0]
    day1 = stock.index[1].date().isoformat()  # daily stamps are exchange dates
    assert t["date"] == day1 and t["price"] == pytest.approx(float(stock["open"].iloc[1]))


def test_delisted_symbol_is_liquidated():
    stock = bars([10.0] * 10, splits=0.0, dividends=0.0)
    spy = bars([400.0] * 20, splits=0.0, dividends=0.0)
    md = FrameMD({"DEAD": stock, "SPY": spy})
    res = BacktestEngine(md, "2024-01-02", "2024-02-01", universe=["DEAD"], warmup_days=0).run(BuyAndHold())
    assert (res.trades["side"] == "delisted").any()
    assert any("data ended" in w for w in res.warnings)
