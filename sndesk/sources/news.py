"""News per stock: Finnhub, Alpaca (REST + websocket stream), Yahoo, RSS and SEC 8-K filings.

Headlines get a simple finance-lexicon tone score (-1 .. +1) used by sentiment tracking.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING

import pandas as pd

from ..util import iso, parse_dt, utcnow

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)

POS = set("""beat beats surge surges soar soars jump jumps record upgrade upgraded raise raises raised strong
strength growth profit profitable gain gains rally rallies outperform bullish approval approved wins win
partnership expands expansion higher tops exceeds exceeded boost boosts buyback dividend accelerate
breakthrough optimistic upbeat rebound recovers recovery climbs""".split())
NEG = set("""miss misses missed plunge plunges drop drops fall falls cut cuts downgrade downgraded weak weakness
loss losses lawsuit sued probe investigation recall bearish decline declines lower warns warning layoffs
fraud bankruptcy delay delayed halt halts slump tumble tumbles sink sinks slashes slash disappoint
disappointing concern concerns risk risks subpoena resign resigns default plummets crash""".split())


def tone(text: str | None) -> float:
    words = re.findall(r"[a-z]+", (text or "").lower())
    p = sum(w in POS for w in words)
    n = sum(w in NEG for w in words)
    return 0.0 if p + n == 0 else (p - n) / (p + n)


def _nid(url: str | None, headline: str) -> str:
    return hashlib.sha1((url or headline).encode()).hexdigest()[:24]


def store(services: "Services", items: list[dict]) -> int:
    rows = []
    for it in items:
        if not it.get("headline"):
            continue
        rows.append((_nid(it.get("url"), it["headline"]), (it.get("ticker") or "").upper() or None,
                     it.get("ts") or iso(), it["headline"].strip(), it.get("source"), it.get("url"),
                     (it.get("summary") or "")[:2000], tone(it["headline"] + " " + (it.get("summary") or "")),
                     it.get("provider")))
    services.db.executemany("INSERT OR IGNORE INTO news(id, ticker, ts, headline, source, url, summary, sentiment,"
                            " provider) VALUES(?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


# ------------------------------------------------------------------ fetchers
def from_finnhub(s: "Services", ticker: str) -> list[dict]:
    if not s.finnhub.enabled:
        return []
    out = []
    for n in s.finnhub.company_news(ticker):
        ts = pd.Timestamp(n.get("datetime", 0), unit="s", tz="UTC").isoformat()
        out.append({"ticker": ticker, "ts": ts, "headline": n.get("headline"), "source": n.get("source"),
                    "url": n.get("url"), "summary": n.get("summary"), "provider": "finnhub"})
    return out


def from_alpaca(s: "Services", ticker: str) -> list[dict]:
    if not s.cfg.has_key("alpaca_key_id", "alpaca_secret"):
        return []
    js = s.http.get("https://data.alpaca.markets/v1beta1/news", feed="news:alpaca", ttl=300,
                    headers={"APCA-API-KEY-ID": s.cfg.key("alpaca_key_id"),
                             "APCA-API-SECRET-KEY": s.cfg.key("alpaca_secret")},
                    params={"symbols": ticker.upper(), "limit": 50, "sort": "desc"})
    return [{"ticker": ticker, "ts": n.get("created_at"), "headline": n.get("headline"), "source": n.get("source"),
             "url": n.get("url"), "summary": n.get("summary"), "provider": "alpaca"} for n in js.get("news", [])]


def from_yahoo(_s: "Services", ticker: str) -> list[dict]:
    import yfinance as yf
    out = []
    for n in yf.Ticker(ticker).news or []:
        c = n.get("content") or n  # new and old yfinance formats
        url = ((c.get("canonicalUrl") or {}).get("url") if isinstance(c.get("canonicalUrl"), dict) else None) \
            or c.get("link")
        ts = c.get("pubDate") or c.get("providerPublishTime")
        if isinstance(ts, (int, float)):
            ts = pd.Timestamp(ts, unit="s", tz="UTC").isoformat()
        prov = c.get("provider")
        out.append({"ticker": ticker, "ts": ts, "headline": c.get("title"),
                    "source": prov.get("displayName") if isinstance(prov, dict) else c.get("publisher"),
                    "url": url, "summary": c.get("summary"), "provider": "yahoo"})
    return out


def parse_rss(xml: bytes | str, ticker: str | None = None, provider: str = "rss") -> list[dict]:
    root = ET.fromstring(xml if isinstance(xml, bytes) else xml.encode())
    out = []
    for item in root.iter("item"):
        pub = item.findtext("pubDate")
        try:
            ts = parsedate_to_datetime(pub).isoformat() if pub else None
        except (TypeError, ValueError):
            ts = None
        src = item.find("source")
        out.append({"ticker": ticker, "ts": ts, "headline": (item.findtext("title") or "").strip(),
                    "source": src.text if src is not None else provider, "url": item.findtext("link"),
                    "summary": re.sub(r"<[^>]+>", "", item.findtext("description") or "")[:500], "provider": provider})
    return out


def from_rss(s: "Services", ticker: str) -> list[dict]:
    out = []
    feeds = [("yahoo_rss", f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={ticker}&region=US&lang=en-US"),
             ("google_news", f"https://news.google.com/rss/search?q={ticker}+stock&hl=en-US&gl=US&ceid=US:en")]
    for prov, url in feeds:
        try:
            out += parse_rss(s.http.get(url, feed=f"news:{prov}", as_="bytes", ttl=600), ticker, prov)
        except Exception:
            continue
    return out


def from_8k(s: "Services", ticker: str) -> list[dict]:
    out = []
    for f in s.edgar.events_8k(ticker, limit=15):
        out.append({"ticker": ticker, "ts": f["accepted"] or f["filed"],
                    "headline": f"SEC {f['form']}: {f['item_text'] or f['description'] or 'filing'}",
                    "source": "SEC EDGAR", "url": f["url"], "summary": f"Items {f['items']}", "provider": "sec"})
    return out


FETCHERS = [from_finnhub, from_alpaca, from_yahoo, from_rss, from_8k]


def refresh(s: "Services", ticker: str) -> dict:
    result = {}
    for fn in FETCHERS:
        name = fn.__name__.replace("from_", "")
        try:
            items = fn(s, ticker)
            store(s, items)
            result[name] = len(items)
        except Exception as exc:
            result[name] = f"error: {exc}"
    s.feeds.ok("news")
    return result


def latest(s: "Services", ticker: str | None = None, hours: int | None = None, limit: int = 100) -> pd.DataFrame:
    sql = "SELECT ts, ticker, headline, source, sentiment, url, provider, summary FROM news WHERE 1=1"
    params: list = []
    if ticker:
        sql += " AND ticker=?"
        params.append(ticker.upper())
    if hours:
        sql += " AND ts >= ?"
        params.append(iso(utcnow() - pd.Timedelta(hours=hours)))
    df = s.db.df(sql + " ORDER BY ts DESC LIMIT ?", params + [limit * 3])
    if df.empty:
        return df
    df["ts"] = df["ts"].map(lambda v: parse_dt(v).isoformat() if parse_dt(v) else v)
    df = df.sort_values("ts", ascending=False)
    df["key"] = df["headline"].str.lower().str.replace(r"\W+", " ", regex=True).str.strip().str[:80]
    return df.drop_duplicates("key").drop(columns="key").head(limit)


# --------------------------------------------------------- websocket stream
class AlpacaNewsStream(threading.Thread):
    """Pushes breaking news for all symbols into the database and the browser."""

    URL = "wss://stream.data.alpaca.markets/v1beta1/news"

    def __init__(self, services: "Services"):
        super().__init__(daemon=True, name="alpaca-news")
        self.s = services
        self.stop_flag = threading.Event()

    def run(self) -> None:
        from websockets.sync.client import connect
        backoff = 5
        while not self.stop_flag.is_set():
            try:
                with connect(self.URL, open_timeout=20) as ws:
                    ws.send(json.dumps({"action": "auth", "key": self.s.cfg.key("alpaca_key_id"),
                                        "secret": self.s.cfg.key("alpaca_secret")}))
                    ws.send(json.dumps({"action": "subscribe", "news": ["*"]}))
                    backoff = 5
                    while not self.stop_flag.is_set():
                        for msg in json.loads(ws.recv(timeout=60)):
                            if msg.get("T") != "n":
                                continue
                            syms = msg.get("symbols") or [None]
                            items = [{"ticker": sym, "ts": msg.get("created_at"), "headline": msg.get("headline"),
                                      "source": msg.get("source"), "url": msg.get("url"),
                                      "summary": msg.get("summary"), "provider": "alpaca-stream"} for sym in syms]
                            store(self.s, items)
                            self.s.feeds.ok("news:alpaca-stream")
                            self.s.bus.publish("news", {"headline": msg.get("headline"), "symbols": syms,
                                                        "url": msg.get("url")})
            except TimeoutError:
                continue
            except Exception as exc:
                self.s.feeds.fail("news:alpaca-stream", str(exc))
                time.sleep(backoff)
                backoff = min(300, backoff * 2)
