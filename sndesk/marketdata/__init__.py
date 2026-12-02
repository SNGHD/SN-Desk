"""Market data layer. ``make_market_data`` builds the configured provider wrapped in the cache."""
from __future__ import annotations

from ..config import Config
from ..db import Database
from ..feeds import FeedMonitor
from ..netio import Http
from .base import MarketData, Quote, normalize_bars
from .cached import CachedMarketData
from .historical import HistoricalMarketData
from .synthetic import SyntheticMarketData

__all__ = ["MarketData", "Quote", "CachedMarketData", "HistoricalMarketData", "SyntheticMarketData",
           "make_provider", "make_market_data", "normalize_bars"]


def make_provider(cfg: Config, http: Http, name: str | None = None) -> MarketData:
    from . import providers as p

    name = (name or cfg.get("market_data.provider", "yahoo")).lower()
    if name == "synthetic":
        return SyntheticMarketData()
    if name == "yahoo":
        return p.YahooMarketData()
    if name == "stooq":
        return p.StooqMarketData(http)
    if name == "alpaca":
        return p.AlpacaMarketData(http, cfg.key("alpaca_key_id"), cfg.key("alpaca_secret"))
    if name == "tiingo":
        return p.TiingoMarketData(http, cfg.key("tiingo"))
    if name == "polygon":
        return p.PolygonMarketData(http, cfg.key("polygon"))
    if name == "twelve_data":
        return p.TwelveDataMarketData(http, cfg.key("twelve_data"))
    if name == "alpha_vantage":
        return p.AlphaVantageMarketData(http, cfg.key("alpha_vantage"))
    raise ValueError(f"unknown market data provider '{name}'")


def make_market_data(cfg: Config, db: Database, feeds: FeedMonitor, http: Http) -> CachedMarketData:
    return CachedMarketData(make_provider(cfg, http), db, feeds,
                            quote_ttl=cfg.get("market_data.quote_ttl_seconds", 15),
                            bars_ttl=cfg.get("market_data.bars_ttl_seconds", 900))
