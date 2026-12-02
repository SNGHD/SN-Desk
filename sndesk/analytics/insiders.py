"""Insider analytics: filtering, net buying, cluster-buy detection and insider scoring."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

from ..db import Database
from ..marketdata.base import MarketData
from ..util import utcnow

ROLE_FILTERS = {
    "CEO": "role = 'CEO'",
    "CFO": "role = 'CFO'",
    "OFFICER": "is_officer = 1",
    "DIRECTOR": "is_director = 1",
    "10%": "is_ten_pct = 1",
    "10% OWNER": "is_ten_pct = 1",
}


def load_transactions(db: Database, ticker: str | None = None, days: int | None = 365, side: str | None = None,
                      min_value: float | None = None, role: str | None = None, include_noise: bool = False,
                      owner_cik: str | None = None, limit: int = 5000, by: str = "tx_date") -> pd.DataFrame:
    sql = "SELECT * FROM insider_tx WHERE 1=1"
    params: list = []
    if ticker:
        sql += " AND ticker=?"
        params.append(ticker.upper())
    if days:
        sql += f" AND {by} >= ?"
        params.append((utcnow() - timedelta(days=days)).date().isoformat())
    if side in ("buy", "P"):
        sql += " AND code='P'"
    elif side in ("sell", "S"):
        sql += " AND code='S'"
    elif not include_noise:
        sql += " AND code IN ('P','S')"
    if not include_noise:
        sql += " AND noise_reason IS NULL"
    if min_value:
        sql += " AND value >= ?"
        params.append(min_value)
    if role and role.upper() in ROLE_FILTERS:
        sql += " AND " + ROLE_FILTERS[role.upper()]
    if owner_cik:
        sql += " AND owner_cik=?"
        params.append(owner_cik)
    sql += f" ORDER BY {by} DESC, filed_at DESC LIMIT ?"
    params.append(limit)
    df = db.df(sql, params)
    if not df.empty:
        df["side"] = df["code"].map({"P": "BUY", "S": "SELL"}).fillna(df["code"])
    return df


def net_activity(db: Database, ticker: str, windows=(30, 90)) -> list[dict]:
    out = []
    for w in windows:
        df = load_transactions(db, ticker, days=w)
        buys = df[df["code"] == "P"] if not df.empty else df
        sells = df[df["code"] == "S"] if not df.empty else df
        bv = float(buys["value"].sum()) if not buys.empty else 0.0
        sv = float(sells["value"].sum()) if not sells.empty else 0.0
        out.append({"window": f"{w}d", "buy_value": bv, "sell_value": sv, "net_value": bv - sv,
                    "buyers": int(buys["owner_cik"].nunique()) if not buys.empty else 0,
                    "sellers": int(sells["owner_cik"].nunique()) if not sells.empty else 0,
                    "buy_tx": int(len(buys)), "sell_tx": int(len(sells))})
    return out


def cluster_buys(db: Database, days: int = 30, window_days: int = 14, min_insiders: int = 3,
                 ticker: str | None = None) -> pd.DataFrame:
    """Tickers where >= ``min_insiders`` different insiders made open-market buys within ``window_days``."""
    df = load_transactions(db, ticker=ticker, days=days + window_days, side="buy")
    if df.empty:
        return pd.DataFrame()
    df["tx_date"] = pd.to_datetime(df["tx_date"])
    rows = []
    for t, g in df.groupby("ticker"):
        g = g.sort_values("tx_date")
        dates = g["tx_date"].tolist()
        best = None
        for i, start in enumerate(dates):
            win = g[(g["tx_date"] >= start) & (g["tx_date"] <= start + pd.Timedelta(days=window_days))]
            n = win["owner_cik"].nunique()
            if n >= min_insiders and (best is None or n > best[0] or (n == best[0] and win["value"].sum() > best[1])):
                best = (n, float(win["value"].sum()), win)
        if best is None:
            continue
        n, total, win = best
        if win["tx_date"].max() < pd.Timestamp(utcnow().date() - timedelta(days=days)):
            continue
        rows.append({"ticker": t, "insiders": n, "total_value": total,
                     "first": win["tx_date"].min().date().isoformat(), "last": win["tx_date"].max().date().isoformat(),
                     "names": ", ".join(win["owner_name"].drop_duplicates().head(6)),
                     "roles": ", ".join(win["role"].drop_duplicates()),
                     "company": win["issuer_name"].iloc[0]})
    out = pd.DataFrame(rows)
    return out.sort_values(["insiders", "total_value"], ascending=False) if not out.empty else out


def forward_returns(md: MarketData, ticker: str, dates: list[str], horizon: int,
                    benchmark: str = "SPY") -> pd.DataFrame:
    px = md.get_closes([ticker, benchmark], period="10y")
    if px.empty or ticker.upper() not in px:
        return pd.DataFrame()
    px = px.ffill()
    idx = px.index
    rows = []
    for d in dates:
        ts = pd.Timestamp(d).tz_localize(idx.tz) if idx.tz is not None else pd.Timestamp(d)
        i = idx.searchsorted(ts)
        j = i + horizon
        if i >= len(idx) or j >= len(idx):
            continue
        r = px[ticker.upper()].iloc[j] / px[ticker.upper()].iloc[i] - 1
        b = px[benchmark].iloc[j] / px[benchmark].iloc[i] - 1 if benchmark in px else 0.0
        rows.append({"date": d, "ret": r, "bench": b, "excess": r - b})
    return pd.DataFrame(rows)


def insider_scores(db: Database, md: MarketData, ticker: str | None = None, horizon: int = 63,
                   min_trades: int = 1, prior: float = 4.0, benchmark: str = "SPY") -> pd.DataFrame:
    """Historical hit rate of each insider's open-market purchases.

    hit = the stock beat the benchmark over the next ``horizon`` trading days.
    Score (0-100) shrinks the hit rate toward 50 % for insiders with few trades
    (Bayesian prior of ``prior`` pseudo-trades) and adds the average excess return.
    """
    df = load_transactions(db, ticker=ticker, days=None, side="buy", limit=20000)
    if df.empty:
        return pd.DataFrame()
    rows = []
    for (owner, tkr), g in df.groupby(["owner_cik", "ticker"]):
        dates = sorted(g["tx_date"].dropna().unique().tolist())
        fr = forward_returns(md, tkr, dates, horizon, benchmark)
        if fr.empty:
            continue
        rows.append({"owner_cik": owner, "owner_name": g["owner_name"].iloc[0], "ticker": tkr,
                     "role": g["role"].iloc[0], "buys": len(fr), "hits": int((fr["excess"] > 0).sum()),
                     "avg_excess": float(fr["excess"].mean()), "avg_return": float(fr["ret"].mean()),
                     "last_buy": max(dates)})
    out = pd.DataFrame(rows)
    if out.empty:
        return out
    agg = out.groupby(["owner_cik", "owner_name"], as_index=False).agg(
        tickers=("ticker", lambda s: ", ".join(sorted(set(s)))), role=("role", "first"),
        buys=("buys", "sum"), hits=("hits", "sum"), avg_excess=("avg_excess", "mean"),
        avg_return=("avg_return", "mean"), last_buy=("last_buy", "max"))
    agg = agg[agg["buys"] >= min_trades]
    agg["hit_rate"] = agg["hits"] / agg["buys"]
    shrunk = (agg["hits"] + prior * 0.5) / (agg["buys"] + prior)
    agg["score"] = np.clip(shrunk * 100 + np.clip(agg["avg_excess"], -0.5, 0.5) * 40, 0, 100).round(1)
    return agg.sort_values("score", ascending=False)


def screener_counts(db: Database, days: int = 30) -> pd.DataFrame:
    """Per-ticker insider buy/sell counts and net value for the screener."""
    cutoff = (utcnow() - timedelta(days=days)).date().isoformat()
    return db.df(
        """SELECT ticker,
                  SUM(CASE WHEN code='P' THEN 1 ELSE 0 END) AS insider_buys,
                  SUM(CASE WHEN code='S' THEN 1 ELSE 0 END) AS insider_sells,
                  COUNT(DISTINCT CASE WHEN code='P' THEN owner_cik END) AS insider_buyers,
                  SUM(CASE WHEN code='P' THEN value ELSE 0 END) - SUM(CASE WHEN code='S' THEN value ELSE 0 END)
                    AS insider_net_value
           FROM insider_tx WHERE tx_date >= ? AND noise_reason IS NULL AND code IN ('P','S')
           GROUP BY ticker""", (cutoff,))
