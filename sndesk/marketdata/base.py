"""MarketData interface.

Every price consumer (paper broker, panels, backtester, replay) talks to this
interface, so the same code runs on live, cached and historical prices.

Bar frames are pandas DataFrames indexed by a tz-aware UTC DatetimeIndex with
lower-case columns: open, high, low, close, volume and, when available,
adj_close, dividends, splits.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timedelta

import pandas as pd

from ..util import NY, UTC, utcnow

BAR_COLUMNS = ["open", "high", "low", "close", "volume"]

INTERVAL_SECONDS = {
    "1m": 60, "2m": 120, "5m": 300, "15m": 900, "30m": 1800, "60m": 3600, "1h": 3600,
    "90m": 5400, "1d": 86400, "1wk": 7 * 86400, "1mo": 30 * 86400,
}

PERIOD_DAYS = {"1d": 1, "5d": 7, "1mo": 31, "3mo": 92, "6mo": 183, "ytd": None, "1y": 366,
               "2y": 731, "3y": 1096, "4y": 1461, "5y": 1827, "10y": 3653, "max": 365 * 40}


def period_start(period: str, end: datetime | None = None) -> datetime:
    end = end or utcnow()
    period = period.lower()
    if period == "ytd":
        return datetime(end.year, 1, 1, tzinfo=UTC)
    days = PERIOD_DAYS.get(period)
    if days is None:
        raise ValueError(f"unknown period {period}")
    return end - timedelta(days=days)


@dataclass
class Quote:
    symbol: str
    last: float
    bid: float | None = None
    ask: float | None = None
    prev_close: float | None = None
    volume: float | None = None          # cumulative day volume (live) or bar volume (historical)
    bar_volume: float | None = None      # only set by historical/replay sources
    ts: datetime = field(default_factory=utcnow)
    source: str = ""

    @property
    def change(self) -> float | None:
        return None if not self.prev_close else self.last - self.prev_close

    @property
    def change_pct(self) -> float | None:
        return None if not self.prev_close else self.last / self.prev_close - 1

    def as_dict(self) -> dict:
        return {"symbol": self.symbol, "last": self.last, "bid": self.bid, "ask": self.ask,
                "prev_close": self.prev_close, "change": self.change, "change_pct": self.change_pct,
                "volume": self.volume, "ts": self.ts.isoformat(), "source": self.source}


class MarketData(ABC):
    name = "base"
    is_live = True
    split_adjusted = True   # daily OHLC already adjusted for splits (Yahoo, Alpaca, Polygon...)

    def now(self) -> datetime:
        return utcnow()

    @abstractmethod
    def get_bars(self, symbol: str, start: datetime | str | None = None, end: datetime | str | None = None,
                 interval: str = "1d", period: str | None = None) -> pd.DataFrame:
        ...

    def get_quote(self, symbol: str) -> Quote:
        bars = self.get_bars(symbol, period="1mo", interval="1d")
        if bars.empty:
            raise LookupError(f"no data for {symbol}")
        last = bars.iloc[-1]
        prev = bars.iloc[-2]["close"] if len(bars) > 1 else None
        return Quote(symbol=symbol.upper(), last=float(last["close"]), prev_close=prev,
                     volume=float(last.get("volume") or 0), ts=bars.index[-1].to_pydatetime(),
                     source=self.name)

    def get_quotes(self, symbols: list[str]) -> dict[str, Quote]:
        out: dict[str, Quote] = {}
        for s in symbols:
            try:
                out[s.upper()] = self.get_quote(s)
            except Exception:
                continue
        return out

    def get_closes(self, symbols: list[str], period: str = "1y", start=None, end=None,
                   field_name: str = "close") -> pd.DataFrame:
        """Wide frame of closes (one column per symbol), aligned on dates."""
        cols = {}
        for s in symbols:
            try:
                df = self.get_bars(s, start=start, end=end, period=None if start else period)
            except Exception:
                continue
            if df.empty:
                continue
            col = field_name if field_name in df.columns else "close"
            series = df[col].copy()
            series.index = series.index.normalize() if self._is_daily(df) else series.index
            cols[s.upper()] = series[~series.index.duplicated(keep="last")]
        if not cols:
            return pd.DataFrame()
        return pd.DataFrame(cols).sort_index()

    def avg_daily_volume(self, symbol: str, days: int = 20) -> float | None:
        try:
            df = self.get_bars(symbol, period="3mo", interval="1d")
        except Exception:
            return None
        if df.empty or "volume" not in df:
            return None
        v = df["volume"].tail(days).mean()
        return float(v) if v and v == v else None

    @staticmethod
    def _is_daily(df: pd.DataFrame) -> bool:
        if len(df.index) < 2:
            return True
        return (df.index[1] - df.index[0]) >= pd.Timedelta(hours=20)


def normalize_bars(df: pd.DataFrame) -> pd.DataFrame:
    """Lower-case/rename columns and make the index tz-aware UTC."""
    if df is None or df.empty:
        return pd.DataFrame(columns=BAR_COLUMNS)
    df = df.copy()
    rename = {}
    for c in df.columns:
        key = str(c).strip().lower().replace(" ", "_")
        key = {"adj_close": "adj_close", "adjclose": "adj_close", "stock_splits": "splits",
               "dividend": "dividends", "split": "splits"}.get(key, key)
        rename[c] = key
    df = df.rename(columns=rename)
    idx = pd.DatetimeIndex(pd.to_datetime(df.index))
    midnight = len(idx) > 0 and bool((idx == idx.normalize()).all())
    if idx.tz is None:
        # bare dates (Stooq, Twelve Data, Alpha Vantage) are US exchange dates
        idx = idx.tz_localize(NY) if midnight else idx.tz_localize(UTC)
    elif midnight and str(idx.tz) in ("UTC", "utc", "Etc/UTC", "tzutc()"):
        # daily bars stamped 00:00 UTC (e.g. Tiingo) are exchange dates, not UTC instants
        idx = idx.tz_localize(None).tz_localize(NY)
    idx = idx.tz_convert(UTC)
    df.index = idx
    df.index.name = "ts"
    keep = [c for c in ["open", "high", "low", "close", "adj_close", "volume", "dividends", "splits"] if c in df.columns]
    df = df[keep].sort_index()
    df = df[~df.index.duplicated(keep="last")]
    return df.dropna(subset=["close"])


def to_dt(value) -> datetime | None:
    if value is None:
        return None
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize(UTC)
    return ts.to_pydatetime()
