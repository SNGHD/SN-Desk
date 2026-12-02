"""Sentiment tracking: news tone, Reddit, StockTwits, Google Trends and GDELT."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import TYPE_CHECKING

import pandas as pd

from ..netio import SourceError
from ..util import utcnow
from . import news as newsmod

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
SUBREDDITS = "wallstreetbets+stocks+investing+StockMarket+options"
_reddit_token: dict = {}


def news_tone(s: "Services", ticker: str, days: int = 30) -> dict:
    df = newsmod.latest(s, ticker, hours=days * 24, limit=500)
    if df.empty:
        return {"articles": 0, "avg_tone": None, "daily": pd.Series(dtype=float)}
    df["day"] = pd.to_datetime(df["ts"], utc=True, errors="coerce").dt.floor("D")
    daily = df.groupby("day")["sentiment"].mean()
    return {"articles": int(len(df)), "avg_tone": float(df["sentiment"].mean()),
            "positive": int((df["sentiment"] > 0).sum()), "negative": int((df["sentiment"] < 0).sum()),
            "daily": daily}


def _reddit_auth(s: "Services") -> str:
    if _reddit_token.get("exp", 0) > time.time():
        return _reddit_token["token"]
    cid, secret = s.cfg.key("reddit_client_id"), s.cfg.key("reddit_client_secret")
    if not (cid and secret):
        raise SourceError("reddit: add reddit_client_id / reddit_client_secret (free 'script' app) to config.toml")
    import requests
    r = requests.post("https://www.reddit.com/api/v1/access_token", auth=(cid, secret),
                      data={"grant_type": "client_credentials"},
                      headers={"User-Agent": "sndesk/1.0 (personal research)"}, timeout=20)
    r.raise_for_status()
    js = r.json()
    _reddit_token.update(token=js["access_token"], exp=time.time() + js.get("expires_in", 3600) - 60)
    return _reddit_token["token"]


def reddit(s: "Services", ticker: str, limit: int = 100) -> dict:
    token = _reddit_auth(s)
    js = s.http.get(f"https://oauth.reddit.com/r/{SUBREDDITS}/search", feed="sentiment:reddit", ttl=900,
                    headers={"Authorization": f"bearer {token}", "User-Agent": "sndesk/1.0 (personal research)"},
                    params={"q": f"${ticker} OR {ticker}", "restrict_sr": 1, "sort": "new", "t": "week",
                            "limit": limit})
    posts = [c["data"] for c in js.get("data", {}).get("children", [])]
    rows = [{"ts": pd.Timestamp(p["created_utc"], unit="s", tz="UTC").isoformat(), "subreddit": p["subreddit"],
             "title": p["title"], "score": p["score"], "comments": p["num_comments"],
             "tone": newsmod.tone(p["title"] + " " + (p.get("selftext") or "")[:500]),
             "url": "https://reddit.com" + p["permalink"]} for p in posts]
    df = pd.DataFrame(rows)
    return {"mentions_7d": len(rows), "avg_tone": float(df["tone"].mean()) if len(df) else None,
            "engagement": int(df["score"].sum() + df["comments"].sum()) if len(df) else 0, "posts": df}


def stocktwits(s: "Services", ticker: str) -> dict:
    js = s.http.get(f"https://api.stocktwits.com/api/2/streams/symbol/{ticker.upper()}.json",
                    feed="sentiment:stocktwits", ttl=600)
    msgs = js.get("messages", [])
    bull = sum(1 for m in msgs if ((m.get("entities") or {}).get("sentiment") or {}).get("basic") == "Bullish")
    bear = sum(1 for m in msgs if ((m.get("entities") or {}).get("sentiment") or {}).get("basic") == "Bearish")
    sym = js.get("symbol", {})
    return {"messages": len(msgs), "bullish": bull, "bearish": bear,
            "bull_ratio": bull / (bull + bear) if bull + bear else None,
            "watchlist_count": sym.get("watchlist_count"),
            "recent": pd.DataFrame([{"ts": m.get("created_at"), "user": (m.get("user") or {}).get("username"),
                                     "body": (m.get("body") or "")[:200],
                                     "sentiment": ((m.get("entities") or {}).get("sentiment") or {}).get("basic")}
                                    for m in msgs[:15]])}


def google_trends(term: str) -> pd.Series:
    try:
        from pytrends.request import TrendReq  # optional: pip install pytrends
    except ImportError as exc:
        raise SourceError("google trends: optional package 'pytrends' not installed (pip install pytrends)") from exc
    py = TrendReq(hl="en-US", tz=0)
    py.build_payload([term], timeframe="today 3-m")
    df = py.interest_over_time()
    return df[term] if not df.empty else pd.Series(dtype=float)


def gdelt_tone(s: "Services", query: str, days: int = 30) -> pd.Series:
    js = s.http.get("https://api.gdeltproject.org/api/v2/doc/doc", feed="sentiment:gdelt", ttl=3600,
                    params={"query": f'"{query}" sourcelang:english', "mode": "timelinetone",
                            "timespan": f"{days}d", "format": "json"})
    data = (js.get("timeline") or [{}])[0].get("data", [])
    if not data:
        return pd.Series(dtype=float)
    ser = pd.Series({pd.Timestamp(d["date"]): d["value"] for d in data})
    return ser.sort_index()


def summary(s: "Services", ticker: str, name: str | None = None) -> dict:
    out: dict = {"errors": {}}
    for key, fn in (("news", lambda: news_tone(s, ticker)), ("reddit", lambda: reddit(s, ticker)),
                    ("stocktwits", lambda: stocktwits(s, ticker)),
                    ("gdelt", lambda: gdelt_tone(s, name or ticker)),
                    ("trends", lambda: google_trends(ticker if not name else name.split()[0]))):
        try:
            out[key] = fn()
        except Exception as exc:
            out["errors"][key] = str(exc)[:200]
    scores = []
    if out.get("news", {}).get("avg_tone") is not None:
        scores.append(out["news"]["avg_tone"])
    if out.get("reddit", {}).get("avg_tone") is not None:
        scores.append(out["reddit"]["avg_tone"])
    if out.get("stocktwits", {}).get("bull_ratio") is not None:
        scores.append(out["stocktwits"]["bull_ratio"] * 2 - 1)
    if isinstance(out.get("gdelt"), pd.Series) and len(out["gdelt"]):
        scores.append(max(-1.0, min(1.0, float(out["gdelt"].tail(7).mean()) / 5)))
    out["composite"] = sum(scores) / len(scores) if scores else None
    out["asof"] = utcnow() - timedelta(seconds=0)
    return out
