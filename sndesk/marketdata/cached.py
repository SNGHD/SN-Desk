"""Caching wrapper: memory cache with TTL + daily bars persisted to SQLite.

If the provider fails, cached bars from the database are served instead, so the
terminal keeps working offline with whatever history it has seen.
"""
from __future__ import annotations

import logging
import threading
import time

import pandas as pd

from ..db import Database
from ..feeds import FeedMonitor
from .base import MarketData, Quote, normalize_bars, period_start, to_dt

log = logging.getLogger(__name__)


class CachedMarketData(MarketData):
    def __init__(self, inner: MarketData, db: Database, feeds: FeedMonitor,
                 quote_ttl: float = 15, bars_ttl: float = 900):
        self.inner = inner
        self.db = db
        self.feeds = feeds
        self.quote_ttl = quote_ttl
        self.bars_ttl = bars_ttl
        self.name = inner.name
        self.is_live = inner.is_live
        self.split_adjusted = inner.split_adjusted
        self._bars: dict[tuple, tuple[float, pd.DataFrame]] = {}
        self._quotes: dict[str, tuple[float, Quote]] = {}
        self._lock = threading.Lock()

    @property
    def feed(self) -> str:
        return f"market_data:{self.inner.name}"

    def now(self):
        return self.inner.now()

    # ------------------------------------------------------------------ bars
    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        symbol = symbol.upper()
        key = (symbol, str(start), str(end), interval, period)
        ttl = self.bars_ttl if interval in ("1d", "1wk", "1mo") else 60
        with self._lock:
            hit = self._bars.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        try:
            df = self.inner.get_bars(symbol, start=start, end=end, interval=interval, period=period)
            self.feeds.ok(self.feed)
        except Exception as exc:
            self.feeds.fail(self.feed, f"{symbol}: {exc}")
            df = self._from_db(symbol, interval, start, end, period)
            if df.empty:
                raise
            log.warning("serving %s %s bars from local DB (%s)", symbol, interval, exc)
            return df
        if interval == "1d" and not df.empty:
            self._to_db(symbol, interval, df)
        with self._lock:
            self._bars[key] = (time.time(), df)
            if len(self._bars) > 2000:
                for k in list(self._bars)[:500]:
                    self._bars.pop(k, None)
        return df

    def _to_db(self, symbol: str, interval: str, df: pd.DataFrame) -> None:
        rows = []
        for ts, r in df.iterrows():
            rows.append((symbol, interval, ts.isoformat(), r.get("open"), r.get("high"), r.get("low"),
                         r.get("close"), r.get("adj_close"), r.get("volume"), r.get("dividends"),
                         r.get("splits"), self.inner.name))
        try:
            self.db.executemany(
                "INSERT OR REPLACE INTO bars(symbol, interval, ts, open, high, low, close, adj_close, volume,"
                " dividends, splits, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        except Exception:
            log.exception("could not persist bars for %s", symbol)

    def _from_db(self, symbol, interval, start, end, period) -> pd.DataFrame:
        end_dt = to_dt(end)
        start_dt = to_dt(start) or period_start(period or "1y", end_dt) if (start or period) else None
        sql = "SELECT * FROM bars WHERE symbol=? AND interval=?"
        params: list = [symbol, interval]
        if start_dt:
            sql += " AND ts >= ?"
            params.append(start_dt.isoformat())
        if end_dt:
            sql += " AND ts <= ?"
            params.append(end_dt.isoformat())
        df = self.db.df(sql + " ORDER BY ts", params)
        if df.empty:
            return normalize_bars(pd.DataFrame())
        df = df.set_index("ts").drop(columns=["symbol", "interval", "source"])
        return normalize_bars(df)

    # ---------------------------------------------------------------- quotes
    def get_quote(self, symbol):
        symbol = symbol.upper()
        with self._lock:
            hit = self._quotes.get(symbol)
        if hit and time.time() - hit[0] < self.quote_ttl:
            return hit[1]
        try:
            q = self.inner.get_quote(symbol)
            self.feeds.ok(self.feed)
        except Exception as exc:
            self.feeds.fail(self.feed, f"{symbol}: {exc}")
            if hit:
                return hit[1]
            df = self._from_db(symbol, "1d", None, None, None)
            if df.empty:
                raise
            q = Quote(symbol=symbol, last=float(df["close"].iloc[-1]),
                      prev_close=float(df["close"].iloc[-2]) if len(df) > 1 else None,
                      ts=df.index[-1].to_pydatetime(), source=self.inner.name + " (cached)")
        with self._lock:
            self._quotes[symbol] = (time.time(), q)
        return q

    def get_quotes(self, symbols):
        symbols = [s.upper() for s in symbols]
        now = time.time()
        out, missing = {}, []
        with self._lock:
            for s in symbols:
                hit = self._quotes.get(s)
                if hit and now - hit[0] < self.quote_ttl:
                    out[s] = hit[1]
                else:
                    missing.append(s)
        if missing:
            try:
                fresh = self.inner.get_quotes(missing)
                self.feeds.ok(self.feed)
            except Exception as exc:
                self.feeds.fail(self.feed, str(exc))
                fresh = {}
            with self._lock:
                for s, q in fresh.items():
                    self._quotes[s] = (now, q)
            out.update(fresh)
            for s in missing:  # anything the bulk call missed
                if s not in out:
                    try:
                        out[s] = self.get_quote(s)
                    except Exception:
                        pass
        return out
