"""Stock screener.

Metrics for the universe (watchlist + S&P 100 + extras) are refreshed by a
background job and stored in ``screener_metrics``. Queries are pandas
expressions, and simple English is translated, e.g.

    3+ insider buys in 30 days, market cap over $1B
    -> insider_buys_30d >= 3 and market_cap > 1000000000.0
"""
from __future__ import annotations

import json
import logging
import re
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from ..universe import screener_universe
from ..util import expand_number_suffixes, iso
from . import insiders as ins

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)

PRESETS = {
    "insider_cluster": ("3+ insider buys in 30 days, market cap over $1B", "insider_buyers_30d >= 3 and market_cap > 1e9"),
    "insider_buying": ("Net insider buying, 90 days", "insider_net_value_90d > 0 and insider_buys_90d >= 2"),
    "value": ("Cheap and profitable", "pe > 0 and pe < 15 and roe > 0.12"),
    "momentum": ("Strong 6m momentum above 200d", "ret_6m > 0.2 and above_sma200 == True"),
    "oversold_quality": ("Oversold quality", "rsi14 < 35 and net_margin > 0.1"),
    "squeeze": ("Short squeeze candidates", "short_pct_float > 0.15 and ret_1m > 0"),
    "dividend": ("Dividend payers, low beta", "div_yield > 0.03 and beta < 1"),
    "near_high": ("Within 5% of 52w high", "pct_from_high > -0.05"),
    "upside": ("Analyst target upside > 20%", "target_upside > 0.2 and analysts >= 5"),
}

ALIASES = [
    (r"insider buys? in (\d+) days?", lambda m: f"insider_buys_{_win(m.group(1))}d"),
    (r"insider buyers? in (\d+) days?", lambda m: f"insider_buyers_{_win(m.group(1))}d"),
    (r"insider sells? in (\d+) days?", lambda m: f"insider_sells_{_win(m.group(1))}d"),
    (r"net insider (?:buying|value) in (\d+) days?", lambda m: f"insider_net_value_{_win(m.group(1))}d"),
    (r"market cap(?:italization)?", lambda m: "market_cap"),
    (r"forward p/?e", lambda m: "fwd_pe"), (r"\bp/?e\b", lambda m: "pe"), (r"\bp/?s\b", lambda m: "ps"),
    (r"\bp/?b\b", lambda m: "pb"), (r"dividend yield", lambda m: "div_yield"), (r"short interest", lambda m: "short_pct_float"),
    (r"(\d+)\s*(?:month|m) return", lambda m: f"ret_{m.group(1)}m"), (r"\brsi\b", lambda m: "rsi14"),
    (r"revenue growth", lambda m: "rev_growth"), (r"net margin", lambda m: "net_margin"),
]
OPS = [(r"\b(?:over|above|greater than|more than)\b", ">"), (r"\b(?:under|below|less than)\b", "<"),
       (r"\bat least\b", ">="), (r"\bat most\b", "<="), (r"\bequals?\b", "==")]


def _win(days: str) -> int:
    d = int(days)
    return 30 if d <= 45 else 90


def translate(text: str) -> str:
    q = text.strip()
    q = re.sub(r"(\d+)\+\s*(insider buys?|insider buyers?|insider sells?)", r"\2 >= \1 ", q, flags=re.I)
    # "3+ insider buys in 30 days" -> "insider buys >= 3 in 30 days": fix ordering
    q = re.sub(r"(insider (?:buys?|buyers?|sells?))\s*>=\s*(\d+)\s+in (\d+) days?", r"\1 in \3 days >= \2", q, flags=re.I)
    for pat, repl in ALIASES:
        q = re.sub(pat, repl, q, flags=re.I)
    for pat, op in OPS:
        q = re.sub(pat, op, q, flags=re.I)
    q = re.sub(r"\s*,\s*|\s+&\s+|\bAND\b", " and ", q)
    q = re.sub(r"(\d+(?:\.\d+)?)\s*%", lambda m: str(float(m.group(1)) / 100), q)
    return expand_number_suffixes(q)


def _rsi(close: pd.Series, n: int = 14) -> float | None:
    d = close.diff().dropna()
    if len(d) < n:
        return None
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    rs = up.iloc[-1] / dn.iloc[-1] if dn.iloc[-1] else np.inf
    return float(100 - 100 / (1 + rs))


def compute_metrics(s: "Services", symbol: str, info: dict | None = None) -> dict:
    from ..sources.research import dividend_yield, info as yinfo
    i = info if info is not None else yinfo(symbol)
    m: dict = {"ticker": symbol, "name": i.get("shortName") or i.get("longName"), "sector": i.get("sector"),
               "industry": i.get("industry"), "market_cap": i.get("marketCap"), "pe": i.get("trailingPE"),
               "fwd_pe": i.get("forwardPE"), "ps": i.get("priceToSalesTrailing12Months"), "pb": i.get("priceToBook"),
               "ev_ebitda": i.get("enterpriseToEbitda"), "div_yield": dividend_yield(i), "beta": i.get("beta"),
               "net_margin": i.get("profitMargins"), "roe": i.get("returnOnEquity"), "rev_growth": i.get("revenueGrowth"),
               "short_pct_float": i.get("shortPercentOfFloat"), "analysts": i.get("numberOfAnalystOpinions"),
               "target": i.get("targetMeanPrice")}
    try:
        bars = s.md.get_bars(symbol, period="1y")
    except Exception:
        bars = pd.DataFrame()
    if not bars.empty:
        c = bars["close"]
        last = float(c.iloc[-1])
        m["price"] = last
        for label, n in (("1m", 21), ("3m", 63), ("6m", 126), ("12m", 250)):
            m[f"ret_{label}"] = float(last / c.iloc[-n - 1] - 1) if len(c) > n else None
        r = c.pct_change().dropna()
        m["vol_3m"] = float(r.tail(63).std() * np.sqrt(252)) if len(r) > 20 else None
        m["rsi14"] = _rsi(c)
        m["pct_from_high"] = float(last / c.max() - 1)
        m["above_sma50"] = bool(last > c.tail(50).mean()) if len(c) >= 50 else None
        m["above_sma200"] = bool(last > c.tail(200).mean()) if len(c) >= 200 else None
        m["avg_volume"] = float(bars["volume"].tail(20).mean())
        if m.get("target"):
            m["target_upside"] = m["target"] / last - 1
    return m


def refresh_universe(s: "Services", symbols: list[str] | None = None, fetch_insiders: bool = True) -> int:
    syms = symbols or screener_universe(s.cfg.get("screener.universe", "sp100"),
                                        s.cfg.get("screener.extra_symbols", []), s.watchlist())
    n = 0
    for sym in syms:
        if fetch_insiders and s.cfg.sec_user_agent_ok and "." not in sym and "^" not in sym:
            try:
                s.edgar.form4_for_ticker(sym, limit=20)
            except Exception as exc:
                log.info("form4 %s: %s", sym, exc)
        try:
            m = compute_metrics(s, sym)
        except Exception as exc:
            log.info("metrics %s failed: %s", sym, exc)
            continue
        s.db.execute("INSERT OR REPLACE INTO screener_metrics(ticker, asof, data) VALUES(?,?,?)",
                     (sym, iso(), json.dumps(m, default=str)))
        n += 1
    return n


def load(s: "Services") -> pd.DataFrame:
    rows = s.db.query("SELECT ticker, asof, data FROM screener_metrics")
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([{**json.loads(r["data"]), "asof": r["asof"]} for r in rows])
    for days in (30, 90):
        cnt = ins.screener_counts(s.db, days)
        if not cnt.empty:
            cnt = cnt.rename(columns={c: f"{c}_{days}d" for c in cnt.columns if c != "ticker"})
            df = df.merge(cnt, on="ticker", how="left")
        for c in ("insider_buys", "insider_sells", "insider_buyers", "insider_net_value"):
            col = f"{c}_{days}d"
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0) if col in df else 0
    for c in df.columns:
        if c not in ("ticker", "name", "sector", "industry", "asof", "above_sma50", "above_sma200"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    return df


def run(s: "Services", query: str) -> tuple[pd.DataFrame, str]:
    df = load(s)
    if df.empty:
        return df, query
    q = PRESETS[query][1] if query in PRESETS else translate(query)
    if not q.strip():
        return df, ""
    res = df.query(q, engine="python")
    return res, q
