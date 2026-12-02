"""Replay mode: step through a past trading day bar by bar and trade it as if live.

The replay account is separate from the main paper account. Only bars that had
closed at the replay clock are visible, so there is no lookahead.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pandas as pd

from .broker import CostModel, SimulatedBroker
from .db import Database
from .events import EventBus
from .marketdata.base import MarketData
from .marketdata.historical import HistoricalMarketData
from .util import NY, UTC, is_trading_day


class ReplaySession:
    ACCOUNT = "replay"

    def __init__(self, db: Database, provider: MarketData, day: date | str, symbols: list[str],
                 interval: str = "5m", costs: CostModel | None = None, starting_cash: float = 100_000.0,
                 bus: EventBus | None = None):
        self.day = pd.Timestamp(day).date()
        if not is_trading_day(self.day):
            raise ValueError(f"{self.day} is not a US trading day")
        self.symbols = [s.upper() for s in symbols]
        self.interval = interval
        start = datetime(self.day.year, self.day.month, self.day.day, 9, 30, tzinfo=NY)
        end = start + timedelta(hours=6, minutes=30)
        frames = {}
        for s in self.symbols:
            df = provider.get_bars(s, start=start.astimezone(UTC), end=end.astimezone(UTC), interval=interval)
            df = df[(df.index >= start) & (df.index < end)]
            if df.empty:
                raise ValueError(f"no {interval} bars for {s} on {self.day} "
                                 "(Yahoo keeps 1m bars ~30 days and 5m/15m bars ~60 days)")
            frames[s] = df
        self.md = HistoricalMarketData(frames, interval, clock=start)
        self.timeline = self.md.timeline()
        self.pos = 0
        self.md.set_clock(self.timeline[0])
        self.broker = SimulatedBroker(db, self.md, costs=costs, account=self.ACCOUNT,
                                      starting_cash=starting_cash, bus=bus)
        self.broker.reset(starting_cash)

    @property
    def clock(self) -> datetime:
        return self.md.now()

    @property
    def finished(self) -> bool:
        return self.pos >= len(self.timeline) - 1

    def step(self, n: int = 1) -> dict:
        for _ in range(max(1, n)):
            if self.finished:
                break
            self.pos += 1
            self.md.set_clock(self.timeline[self.pos])
            self.broker.process_open_orders()
        if self.finished:
            self.broker.expire_day_orders()
        self.broker.snapshot_balance()
        return self.state()

    def state(self) -> dict:
        quotes = {}
        for s in self.symbols:
            try:
                q = self.md.get_quote(s)
                quotes[s] = {"last": q.last, "change_pct": q.last / float(self.md.frames[s]["open"].iloc[0]) - 1}
            except LookupError:
                quotes[s] = {"last": None, "change_pct": None}
        return {"day": self.day.isoformat(), "clock": self.clock.astimezone(NY).strftime("%H:%M"),
                "bar": self.pos + 1, "bars": len(self.timeline), "finished": self.finished,
                "interval": self.interval, "quotes": quotes, "balance": self.broker.get_balance().as_dict()}
