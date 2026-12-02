"""Short interest, squeeze indicators and unusual options activity.

* FINRA Reg SHO daily short-sale volume files (official, free)
* Short interest (% float, days to cover) from Yahoo's quote summary
* Option chains from Yahoo; unusual activity = big volume vs. open interest
* Unusual Whales flow alerts if you have a key
"""
from __future__ import annotations

import io
import logging
from datetime import date

import numpy as np
import pandas as pd

from ..config import Config
from ..db import Database
from ..netio import FOREVER, Http, SourceError
from ..util import business_days_back

log = logging.getLogger(__name__)
FINRA_URL = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{d}.txt"


def fetch_short_volume_day(http: Http, db: Database, d: date) -> int:
    key = f"finra_day_{d.isoformat()}"
    if db.kv_get(key):
        return 0
    try:
        txt = http.get(FINRA_URL.format(d=d.strftime("%Y%m%d")), feed="finra", as_="text",
                       ttl=FOREVER if d < date.today() else 3600)
    except SourceError:
        return 0
    df = pd.read_csv(io.StringIO(txt), sep="|")
    df = df[pd.to_numeric(df["ShortVolume"], errors="coerce").notna()]
    rows = [(d.isoformat(), str(r.Symbol), float(r.ShortVolume), float(r.ShortExemptVolume), float(r.TotalVolume))
            for r in df.itertuples()]
    db.executemany("INSERT OR REPLACE INTO short_volume(date, symbol, short_volume, short_exempt, total_volume)"
                   " VALUES(?,?,?,?,?)", rows)
    if d < date.today():
        db.kv_set(key, True)
    return len(rows)


def short_volume(http: Http, db: Database, symbol: str, days: int = 20) -> pd.DataFrame:
    for d in business_days_back(days):
        fetch_short_volume_day(http, db, d)
    df = db.df("SELECT date, short_volume, short_exempt, total_volume FROM short_volume WHERE symbol=?"
               " ORDER BY date DESC LIMIT ?", (symbol.upper(), days))
    if not df.empty:
        df["short_ratio"] = df["short_volume"] / df["total_volume"].replace(0, np.nan)
    return df


def yahoo_info(symbol: str) -> dict:
    import yfinance as yf
    try:
        return yf.Ticker(symbol).info or {}
    except Exception as exc:
        raise SourceError(f"yahoo info: {exc}") from exc


def squeeze_metrics(info: dict, bars: pd.DataFrame, short_vol: pd.DataFrame | None = None) -> dict:
    """Combine short interest, days to cover, short-volume trend, momentum and volume spike into 0-100."""
    spf = info.get("shortPercentOfFloat")
    dtc = info.get("shortRatio")
    shares_short = info.get("sharesShort")
    prior = info.get("sharesShortPriorMonth")
    si_change = (shares_short / prior - 1) if shares_short and prior else None
    close = bars["close"] if not bars.empty else pd.Series(dtype=float)
    mom20 = float(close.iloc[-1] / close.iloc[-21] - 1) if len(close) > 21 else None
    above50 = bool(close.iloc[-1] > close.tail(50).mean()) if len(close) >= 50 else None
    vol_spike = None
    if not bars.empty and len(bars) > 21:
        vol_spike = float(bars["volume"].iloc[-1] / max(1.0, bars["volume"].iloc[-21:-1].mean()))
    svr = float(short_vol["short_ratio"].head(5).mean()) if short_vol is not None and not short_vol.empty else None
    score = 0.0
    if spf:
        score += min(40, spf * 100 * 1.6)        # 25 % of float -> 40 pts
    if dtc:
        score += min(20, dtc * 3)                # ~7 days to cover -> 20 pts
    if mom20 is not None:
        score += float(np.clip(mom20 * 100, 0, 15))
    if vol_spike:
        score += float(np.clip((vol_spike - 1) * 7.5, 0, 15))
    if si_change and si_change > 0:
        score += min(10, si_change * 50)
    return {"short_pct_float": spf, "days_to_cover": dtc, "shares_short": shares_short,
            "short_interest_change": si_change, "short_volume_ratio_5d": svr, "momentum_20d": mom20,
            "above_50d_avg": above50, "volume_spike": vol_spike, "float_shares": info.get("floatShares"),
            "squeeze_score": round(min(100.0, score), 1),
            "short_interest_date": info.get("dateShortInterest")}


def option_chain(symbol: str, expiry: str | None = None) -> tuple[list[str], pd.DataFrame, pd.DataFrame]:
    import yfinance as yf
    t = yf.Ticker(symbol)
    expiries = list(t.options or [])
    if not expiries:
        return [], pd.DataFrame(), pd.DataFrame()
    exp = expiry if expiry in expiries else expiries[0]
    ch = t.option_chain(exp)
    return expiries, ch.calls.assign(expiry=exp), ch.puts.assign(expiry=exp)


def unusual_options(symbol: str, max_expiries: int = 4, min_volume: int = 500, min_ratio: float = 2.0) -> dict:
    import yfinance as yf
    t = yf.Ticker(symbol)
    expiries = list(t.options or [])[:max_expiries]
    frames = []
    for exp in expiries:
        try:
            ch = t.option_chain(exp)
        except Exception:
            continue
        for kind, df in (("CALL", ch.calls), ("PUT", ch.puts)):
            if df is None or df.empty:
                continue
            frames.append(df.assign(type=kind, expiry=exp))
    if not frames:
        return {"unusual": pd.DataFrame(), "summary": {}}
    allc = pd.concat(frames, ignore_index=True)
    allc["volume"] = pd.to_numeric(allc["volume"], errors="coerce").fillna(0)
    allc["openInterest"] = pd.to_numeric(allc["openInterest"], errors="coerce").fillna(0)
    allc["vol_oi"] = allc["volume"] / allc["openInterest"].replace(0, np.nan)
    allc["premium"] = allc["volume"] * allc["lastPrice"].fillna(0) * 100
    mask = (allc["volume"] >= min_volume) & ((allc["vol_oi"] >= min_ratio) | (allc["openInterest"] == 0))
    unusual = allc[mask].sort_values("premium", ascending=False)
    cv = allc.loc[allc["type"] == "CALL", "volume"].sum()
    pv = allc.loc[allc["type"] == "PUT", "volume"].sum()
    summary = {"call_volume": float(cv), "put_volume": float(pv), "put_call_ratio": float(pv / cv) if cv else None,
               "call_premium": float(allc.loc[allc["type"] == "CALL", "premium"].sum()),
               "put_premium": float(allc.loc[allc["type"] == "PUT", "premium"].sum()),
               "expiries_scanned": len(expiries)}
    cols = ["type", "expiry", "strike", "lastPrice", "volume", "openInterest", "vol_oi", "impliedVolatility",
            "premium", "inTheMoney"]
    return {"unusual": unusual[[c for c in cols if c in unusual.columns]], "summary": summary}


def unusual_whales_flow(http: Http, cfg: Config, symbol: str) -> pd.DataFrame:
    key = cfg.key("unusual_whales")
    if not key:
        return pd.DataFrame()
    js = http.get("https://api.unusualwhales.com/api/option-trades/flow-alerts", feed="unusual_whales",
                  headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
                  params={"ticker_symbol": symbol.upper(), "limit": 50}, ttl=300)
    return pd.DataFrame(js.get("data") or [])
