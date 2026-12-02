"""Concrete MarketData providers.

* YahooMarketData   - yfinance (unofficial, no key, default)
* StooqMarketData   - Stooq daily CSV (no key)
* AlpacaMarketData  - Alpaca data API (free key, IEX feed)
* TiingoMarketData  - Tiingo daily (free key; has split factors and dividends)
* PolygonMarketData - Polygon.io aggregates (free key, delayed)
* TwelveDataMarketData, AlphaVantageMarketData - free keys, tight rate limits
"""
from __future__ import annotations

import io
import logging
from datetime import timedelta

import pandas as pd

from ..netio import Http
from ..util import utcnow
from .base import MarketData, Quote, normalize_bars, period_start, to_dt

log = logging.getLogger(__name__)


def _range(start, end, period, default="1y"):
    end_dt = to_dt(end) or utcnow()
    start_dt = to_dt(start) or period_start(period or default, end_dt)
    return start_dt, end_dt


# --------------------------------------------------------------------- Yahoo
YAHOO_PERIODS = {"1d", "5d", "1mo", "3mo", "6mo", "1y", "2y", "5y", "10y", "ytd", "max"}


class YahooMarketData(MarketData):
    name = "yahoo"

    def __init__(self) -> None:
        import yfinance as yf  # imported lazily so the rest of the app works without it
        self.yf = yf

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        t = self.yf.Ticker(symbol)
        kw = dict(interval=interval, auto_adjust=False, actions=True)
        if start is not None:
            kw["start"] = to_dt(start)
            if end is not None:
                kw["end"] = to_dt(end)
        elif (period or "1y") in YAHOO_PERIODS:
            kw["period"] = period or "1y"
        else:  # e.g. "3y" is not a Yahoo period: convert to a start date
            kw["start"] = period_start(period)
        df = t.history(**kw)
        return normalize_bars(df)

    def get_quote(self, symbol):
        t = self.yf.Ticker(symbol)
        fi = t.fast_info
        last = fi.get("lastPrice") if hasattr(fi, "get") else fi.last_price
        prev = fi.get("previousClose") if hasattr(fi, "get") else fi.previous_close
        vol = fi.get("lastVolume") if hasattr(fi, "get") else fi.last_volume
        if last is None or last != last:
            return super().get_quote(symbol)
        return Quote(symbol=symbol.upper(), last=float(last), prev_close=float(prev) if prev else None,
                     volume=float(vol) if vol else None, ts=utcnow(), source=self.name)

    def get_quotes(self, symbols):
        if not symbols:
            return {}
        df = self.yf.download(list(symbols), period="5d", interval="1d", group_by="ticker",
                              auto_adjust=False, progress=False, threads=True)
        out = {}
        for s in symbols:
            try:
                sub = df[s] if isinstance(df.columns, pd.MultiIndex) else df
                sub = sub.dropna(subset=["Close"])
                if sub.empty:
                    continue
                last = float(sub["Close"].iloc[-1])
                prev = float(sub["Close"].iloc[-2]) if len(sub) > 1 else None
                out[s.upper()] = Quote(symbol=s.upper(), last=last, prev_close=prev,
                                       volume=float(sub["Volume"].iloc[-1] or 0),
                                       ts=pd.Timestamp(sub.index[-1]).to_pydatetime(), source=self.name)
            except Exception:
                continue
        return out


# --------------------------------------------------------------------- Stooq
class StooqMarketData(MarketData):
    name = "stooq"

    def __init__(self, http: Http, suffix: str = ".us"):
        self.http = http
        self.suffix = suffix

    def _sym(self, symbol: str) -> str:
        s = symbol.lower()
        if "." in s or s.startswith("^"):
            return s
        return s + self.suffix

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        if interval not in ("1d", "1wk", "1mo"):
            raise ValueError("Stooq only provides daily/weekly/monthly bars")
        start_dt, end_dt = _range(start, end, period)
        txt = self.http.get("https://stooq.com/q/d/l/", feed="market_data:stooq", as_="text", ttl=900,
                            params={"s": self._sym(symbol), "i": interval[1] if interval != "1d" else "d",
                                    "d1": start_dt.strftime("%Y%m%d"), "d2": end_dt.strftime("%Y%m%d")})
        if not txt.strip() or txt.lower().startswith("no data"):
            return normalize_bars(pd.DataFrame())
        df = pd.read_csv(io.StringIO(txt), parse_dates=["Date"]).set_index("Date")
        return normalize_bars(df)


# -------------------------------------------------------------------- Alpaca
class AlpacaMarketData(MarketData):
    name = "alpaca"
    BASE = "https://data.alpaca.markets/v2"
    TF = {"1m": "1Min", "5m": "5Min", "15m": "15Min", "30m": "30Min", "60m": "1Hour", "1h": "1Hour",
          "1d": "1Day", "1wk": "1Week", "1mo": "1Month"}

    def __init__(self, http: Http, key_id: str, secret: str, feed: str = "iex"):
        self.http = http
        self.headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret}
        self.feed = feed

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        start_dt, end_dt = _range(start, end, period)
        rows, token = [], None
        while True:
            params = {"timeframe": self.TF.get(interval, "1Day"), "start": start_dt.isoformat(),
                      "end": end_dt.isoformat(), "adjustment": "split", "feed": self.feed, "limit": 10000}
            if token:
                params["page_token"] = token
            js = self.http.get(f"{self.BASE}/stocks/{symbol.upper()}/bars", feed="market_data:alpaca",
                               params=params, headers=self.headers, ttl=60)
            rows += js.get("bars") or []
            token = js.get("next_page_token")
            if not token:
                break
        if not rows:
            return normalize_bars(pd.DataFrame())
        df = pd.DataFrame(rows).rename(columns={"t": "ts", "o": "open", "h": "high", "l": "low",
                                                "c": "close", "v": "volume"}).set_index("ts")
        return normalize_bars(df)

    def get_quotes(self, symbols):
        js = self.http.get(f"{self.BASE}/stocks/snapshots", feed="market_data:alpaca", headers=self.headers,
                           params={"symbols": ",".join(s.upper() for s in symbols), "feed": self.feed}, ttl=5)
        out = {}
        for sym, snap in (js or {}).items():
            if not snap:
                continue
            trade = snap.get("latestTrade") or {}
            q = snap.get("latestQuote") or {}
            daily = snap.get("dailyBar") or {}
            prev = snap.get("prevDailyBar") or {}
            last = trade.get("p") or daily.get("c")
            if not last:
                continue
            out[sym] = Quote(symbol=sym, last=float(last), bid=q.get("bp") or None, ask=q.get("ap") or None,
                             prev_close=prev.get("c"), volume=daily.get("v"),
                             ts=to_dt(trade.get("t")) or utcnow(), source=self.name)
        return out

    def get_quote(self, symbol):
        q = self.get_quotes([symbol]).get(symbol.upper())
        if not q:
            raise LookupError(f"no Alpaca snapshot for {symbol}")
        return q


# -------------------------------------------------------------------- Tiingo
class TiingoMarketData(MarketData):
    name = "tiingo"
    split_adjusted = False  # raw OHLC + splitFactor column

    def __init__(self, http: Http, token: str):
        self.http = http
        self.token = token

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        start_dt, end_dt = _range(start, end, period)
        if interval == "1d":
            js = self.http.get(f"https://api.tiingo.com/tiingo/daily/{symbol.lower()}/prices",
                               feed="market_data:tiingo", ttl=900,
                               params={"startDate": start_dt.date().isoformat(), "endDate": end_dt.date().isoformat(),
                                       "token": self.token})
            if not js:
                return normalize_bars(pd.DataFrame())
            df = pd.DataFrame(js).set_index("date")
            # Tiingo: raw OHLC + adjClose + divCash + splitFactor (1.0 = no split)
            df = df.rename(columns={"adjClose": "adj_close", "divCash": "dividends"})
            df["splits"] = df["splitFactor"].where(df["splitFactor"] != 1.0, 0.0)
            return normalize_bars(df[["open", "high", "low", "close", "adj_close", "volume", "dividends", "splits"]])
        js = self.http.get(f"https://api.tiingo.com/iex/{symbol.lower()}/prices", feed="market_data:tiingo", ttl=60,
                           params={"startDate": start_dt.date().isoformat(), "resampleFreq": interval.replace("m", "min"),
                                   "token": self.token})
        return normalize_bars(pd.DataFrame(js).set_index("date")) if js else normalize_bars(pd.DataFrame())


# ------------------------------------------------------------------- Polygon
class PolygonMarketData(MarketData):
    name = "polygon"
    SPAN = {"1m": (1, "minute"), "5m": (5, "minute"), "15m": (15, "minute"), "30m": (30, "minute"),
            "60m": (1, "hour"), "1h": (1, "hour"), "1d": (1, "day"), "1wk": (1, "week"), "1mo": (1, "month")}

    def __init__(self, http: Http, key: str):
        self.http = http
        self.key = key

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        start_dt, end_dt = _range(start, end, period)
        mult, span = self.SPAN.get(interval, (1, "day"))
        js = self.http.get(
            f"https://api.polygon.io/v2/aggs/ticker/{symbol.upper()}/range/{mult}/{span}/"
            f"{start_dt.date().isoformat()}/{end_dt.date().isoformat()}",
            feed="market_data:polygon", ttl=300, params={"adjusted": "true", "limit": 50000, "apiKey": self.key})
        res = js.get("results") or []
        if not res:
            return normalize_bars(pd.DataFrame())
        df = pd.DataFrame(res)
        df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True)
        df = df.rename(columns={"o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"}).set_index("ts")
        return normalize_bars(df)


# --------------------------------------------------------------- Twelve Data
class TwelveDataMarketData(MarketData):
    name = "twelve_data"
    IV = {"1m": "1min", "5m": "5min", "15m": "15min", "30m": "30min", "60m": "1h", "1h": "1h",
          "1d": "1day", "1wk": "1week", "1mo": "1month"}

    def __init__(self, http: Http, key: str):
        self.http = http
        self.key = key

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        start_dt, end_dt = _range(start, end, period)
        js = self.http.get("https://api.twelvedata.com/time_series", feed="market_data:twelve_data", ttl=300,
                           params={"symbol": symbol.upper(), "interval": self.IV.get(interval, "1day"),
                                   "start_date": start_dt.strftime("%Y-%m-%d %H:%M:%S"),
                                   "end_date": end_dt.strftime("%Y-%m-%d %H:%M:%S"),
                                   "outputsize": 5000, "apikey": self.key})
        vals = js.get("values") or []
        if not vals:
            return normalize_bars(pd.DataFrame())
        df = pd.DataFrame(vals).set_index("datetime").astype(float)
        return normalize_bars(df)


# ------------------------------------------------------------- Alpha Vantage
class AlphaVantageMarketData(MarketData):
    name = "alpha_vantage"

    def __init__(self, http: Http, key: str):
        self.http = http
        self.key = key

    def get_bars(self, symbol, start=None, end=None, interval="1d", period=None):
        start_dt, end_dt = _range(start, end, period)
        full = (end_dt - start_dt) > timedelta(days=140)
        js = self.http.get("https://www.alphavantage.co/query", feed="market_data:alpha_vantage", ttl=3600,
                           params={"function": "TIME_SERIES_DAILY", "symbol": symbol.upper(),
                                   "outputsize": "full" if full else "compact", "apikey": self.key})
        series = js.get("Time Series (Daily)") or {}
        if not series:
            raise LookupError(js.get("Note") or js.get("Information") or f"no Alpha Vantage data for {symbol}")
        df = pd.DataFrame(series).T
        df.columns = [c.split(". ", 1)[-1] for c in df.columns]
        df = normalize_bars(df.astype(float))
        return df[(df.index >= start_dt) & (df.index <= end_dt)]

