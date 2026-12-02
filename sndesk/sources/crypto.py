"""Crypto: CoinGecko market overview + live price websocket (Binance or Coinbase)."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import TYPE_CHECKING

import pandas as pd

from ..netio import Http

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
LIVE_PRICES: dict[str, dict] = {}


def coingecko_markets(http: Http, n: int = 25, vs: str = "usd") -> pd.DataFrame:
    js = http.get("https://api.coingecko.com/api/v3/coins/markets", feed="coingecko", ttl=120,
                  params={"vs_currency": vs, "order": "market_cap_desc", "per_page": n, "page": 1,
                          "price_change_percentage": "24h,7d"})
    return pd.DataFrame([{"symbol": c["symbol"].upper(), "name": c["name"], "price": c["current_price"],
                          "change_24h": (c.get("price_change_percentage_24h_in_currency") or 0) / 100,
                          "change_7d": (c.get("price_change_percentage_7d_in_currency") or 0) / 100,
                          "market_cap": c.get("market_cap"), "volume_24h": c.get("total_volume")} for c in js])


class CryptoStream(threading.Thread):
    """Streams trades into LIVE_PRICES and pushes 'crypto' events to the browser (throttled)."""

    def __init__(self, services: "Services", venue: str, symbols: list[str]):
        super().__init__(daemon=True, name=f"crypto-{venue}")
        self.s = services
        self.venue = venue
        self.symbols = symbols
        self._last_push = 0.0

    def _url_and_sub(self):
        if self.venue == "binance":
            streams = "/".join(f"{x.lower()}@trade" for x in self.symbols)
            return f"wss://stream.binance.com:9443/stream?streams={streams}", None
        products = [x if "-" in x else x.replace("USDT", "-USD").replace("USD", "-USD").replace("--", "-")
                    for x in self.symbols]
        return "wss://ws-feed.exchange.coinbase.com", {"type": "subscribe", "product_ids": products,
                                                       "channels": ["ticker"]}

    def run(self) -> None:
        from websockets.sync.client import connect
        url, sub = self._url_and_sub()
        while True:
            try:
                with connect(url, open_timeout=20) as ws:
                    if sub:
                        ws.send(json.dumps(sub))
                    while True:
                        msg = json.loads(ws.recv(timeout=60))
                        if self.venue == "binance":
                            d = msg.get("data", {})
                            sym, px = d.get("s"), d.get("p")
                        else:
                            sym, px = msg.get("product_id"), msg.get("price")
                        if not sym or px is None:
                            continue
                        LIVE_PRICES[sym] = {"price": float(px), "ts": time.time(), "venue": self.venue}
                        if time.time() - self._last_push > 2:
                            self._last_push = time.time()
                            self.s.bus.publish("crypto", {"prices": LIVE_PRICES})
                            self.s.feeds.ok(f"crypto:{self.venue}")
            except Exception as exc:
                self.s.feeds.fail(f"crypto:{self.venue}", str(exc))
                time.sleep(10)
