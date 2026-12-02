"""Point-in-time market data over preloaded bars (used by replay mode).

Nothing timestamped after the clock is ever visible: a bar becomes visible only
once it has *closed* (bar start + bar length <= clock).
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from .base import INTERVAL_SECONDS, MarketData, Quote, to_dt


class HistoricalMarketData(MarketData):
    name = "historical"
    is_live = False

    def __init__(self, frames: dict[str, pd.DataFrame], interval: str, clock: datetime):
        self.frames = {k.upper(): v.sort_index() for k, v in frames.items()}
        self.interval = interval
        self.bar_len = timedelta(seconds=INTERVAL_SECONDS.get(interval, 86400))
        self.clock = to_dt(clock)

    def now(self) -> datetime:
        return self.clock

    def set_clock(self, clock: datetime) -> None:
        self.clock = to_dt(clock)

    def timeline(self) -> list[pd.Timestamp]:
        idx = sorted(set().union(*[set(df.index) for df in self.frames.values()])) if self.frames else []
        return [ts + self.bar_len for ts in idx]  # moments when each bar completes

    def _visible(self, symbol: str) -> pd.DataFrame:
        df = self.frames.get(symbol.upper())
        if df is None:
            raise LookupError(f"{symbol} not loaded in this replay")
        return df[df.index + self.bar_len <= self.clock]

    def get_bars(self, symbol, start=None, end=None, interval=None, period=None):
        df = self._visible(symbol)
        if start is not None:
            df = df[df.index >= to_dt(start)]
        if end is not None:
            df = df[df.index <= to_dt(end)]
        return df

    def get_quote(self, symbol):
        df = self._visible(symbol)
        if df.empty:
            raise LookupError(f"no {symbol} bar has completed yet at {self.clock:%H:%M}")
        last = df.iloc[-1]
        prev = float(df["close"].iloc[-2]) if len(df) > 1 else float(last["open"])
        return Quote(symbol=symbol.upper(), last=float(last["close"]), prev_close=prev,
                     volume=float(df["volume"].sum()), bar_volume=float(last["volume"]),
                     ts=(df.index[-1] + self.bar_len).to_pydatetime(), source="replay")
