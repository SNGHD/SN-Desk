"""Deterministic synthetic prices for offline development and tests.

Prices are clearly labelled SYNTHETIC in the UI. Never use them for decisions.
"""
from __future__ import annotations

import zlib
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from ..util import NY, UTC, is_trading_day, last_trading_day, utcnow
from .base import INTERVAL_SECONDS, MarketData, Quote, normalize_bars, period_start, to_dt

_START = date(2012, 1, 3)


def _seed(*parts: object) -> int:
    return zlib.crc32("|".join(map(str, parts)).encode()) & 0x7FFFFFFF


class SyntheticMarketData(MarketData):
    name = "synthetic"

    def __init__(self, anchors: dict[str, float] | None = None, salts: dict[str, str] | None = None) -> None:
        self._daily: dict[str, pd.DataFrame] = {}
        # Demo mode: scale a symbol's series so it ends at a chosen price, and pick the random "shape" per symbol.
        self.anchors = {k.upper(): float(v) for k, v in (anchors or {}).items()}
        self.salts = {k.upper(): str(v) for k, v in (salts or {}).items()}

    def _days(self) -> list[date]:
        end = last_trading_day()
        days, d = [], _START
        while d <= end:
            if is_trading_day(d):
                days.append(d)
            d += timedelta(days=1)
        return days

    def daily(self, symbol: str) -> pd.DataFrame:
        symbol = symbol.upper()
        if symbol in self._daily:
            return self._daily[symbol]
        rng = np.random.RandomState(_seed(symbol, self.salts[symbol]) if symbol in self.salts else _seed(symbol))
        days = self._days()
        n = len(days)
        start_price = 20 + rng.rand() * 280
        vol = 0.18 + rng.rand() * 0.27
        drift = 0.05 + rng.rand() * 0.07
        dt = 1 / 252
        rets = (drift - 0.5 * vol**2) * dt + vol * np.sqrt(dt) * rng.standard_normal(n)
        close = start_price * np.exp(np.cumsum(rets))
        gap = vol * np.sqrt(dt) * 0.3 * rng.standard_normal(n)
        open_ = np.concatenate([[start_price], close[:-1]]) * np.exp(gap)
        spread = np.abs(vol * np.sqrt(dt) * rng.standard_normal(n)) * close
        high = np.maximum(open_, close) + spread * 0.6
        low = np.minimum(open_, close) - spread * 0.6
        volume = np.exp(rng.normal(np.log(2e6 + rng.rand() * 3e7), 0.35, n)).round()
        idx = pd.DatetimeIndex([datetime(d.year, d.month, d.day, 16, 0, tzinfo=NY) for d in days]).normalize()
        df = pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "adj_close": close,
                           "volume": volume, "dividends": 0.0, "splits": 0.0}, index=idx)
        anchor = self.anchors.get(symbol)
        if anchor:
            k = anchor / float(df["close"].iloc[-1])
            for col in ("open", "high", "low", "close", "adj_close"):
                df[col] = df[col] * k
        df = normalize_bars(df)
        self._daily[symbol] = df
        return df

    def intraday(self, symbol: str, day: date, interval: str = "1m") -> pd.DataFrame:
        daily = self.daily(symbol)
        row = daily[daily.index.date == day] if len(daily) else daily
        if row.empty:
            return normalize_bars(pd.DataFrame())
        o, c, v = float(row["open"].iloc[0]), float(row["close"].iloc[0]), float(row["volume"].iloc[0])
        rng = np.random.RandomState(_seed(symbol, day))
        n = 390
        steps = rng.standard_normal(n) * (abs(np.log(c / o)) + 0.004) / np.sqrt(n) * 1.5
        path = o * np.exp(np.cumsum(steps))
        path = path + (c - path[-1]) * np.linspace(0, 1, n)  # bridge to the daily close
        opens = np.concatenate([[o], path[:-1]])
        noise = np.abs(rng.standard_normal(n)) * o * 0.0005
        start = datetime(day.year, day.month, day.day, 9, 30, tzinfo=NY)
        idx = pd.DatetimeIndex([start + timedelta(minutes=i) for i in range(n)])
        vols = (v / n) * np.exp(rng.normal(0, 0.5, n))
        df = pd.DataFrame({"open": opens, "high": np.maximum(opens, path) + noise,
                           "low": np.minimum(opens, path) - noise, "close": path, "volume": vols.round()}, index=idx)
        minutes = INTERVAL_SECONDS.get(interval, 60) // 60
        if minutes > 1:
            df = df.resample(f"{minutes}min", label="left", closed="left").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        return normalize_bars(df)

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        end_dt = to_dt(end) or utcnow()
        start_dt = to_dt(start) or period_start(period or "1y", end_dt)
        if interval in ("1d", "1wk", "1mo"):
            df = self.daily(symbol)
            df = df[(df.index >= start_dt - timedelta(days=1)) & (df.index <= end_dt)]
            if interval != "1d":
                rule = "W-FRI" if interval == "1wk" else "ME"
                df = df.resample(rule).agg({"open": "first", "high": "max", "low": "min", "close": "last",
                                            "adj_close": "last", "volume": "sum", "dividends": "sum",
                                            "splits": "max"}).dropna(subset=["close"])
            return df
        frames = []
        d = start_dt.astimezone(NY).date()
        while d <= end_dt.astimezone(NY).date():
            if is_trading_day(d):
                frames.append(self.intraday(symbol, d, interval))
            d += timedelta(days=1)
        if not frames:
            return normalize_bars(pd.DataFrame())
        df = pd.concat(frames)
        return df[(df.index >= start_dt) & (df.index <= end_dt)]

    def get_quote(self, symbol):
        df = self.daily(symbol)
        last = df.iloc[-1]
        prev = df["close"].iloc[-2]
        return Quote(symbol=symbol.upper(), last=float(last["close"]), prev_close=float(prev),
                     volume=float(last["volume"]), ts=utcnow().astimezone(UTC), source=self.name)
