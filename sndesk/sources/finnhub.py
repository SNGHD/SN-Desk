"""Finnhub (free key): company news, recommendation trends, peers, earnings calendar, profile."""
from __future__ import annotations

from datetime import date, timedelta

from ..config import Config
from ..netio import Http, SourceError

BASE = "https://finnhub.io/api/v1"


class Finnhub:
    def __init__(self, http: Http, cfg: Config):
        self.http = http
        self.cfg = cfg

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.key("finnhub"))

    def _get(self, path: str, ttl: float = 900, **params):
        if not self.enabled:
            raise SourceError("finnhub: add a free key to [keys] finnhub in config.toml")
        params["token"] = self.cfg.key("finnhub")
        return self.http.get(f"{BASE}{path}", feed="finnhub", params=params, ttl=ttl)

    def company_news(self, symbol: str, days: int = 14) -> list[dict]:
        today = date.today()
        return self._get("/company-news", ttl=600, symbol=symbol.upper(),
                         **{"from": (today - timedelta(days=days)).isoformat(), "to": today.isoformat()})

    def market_news(self, category: str = "general") -> list[dict]:
        return self._get("/news", ttl=600, category=category)

    def recommendations(self, symbol: str) -> list[dict]:
        return self._get("/stock/recommendation", ttl=6 * 3600, symbol=symbol.upper())

    def peers(self, symbol: str) -> list[str]:
        return self._get("/stock/peers", ttl=86400, symbol=symbol.upper())

    def profile(self, symbol: str) -> dict:
        return self._get("/stock/profile2", ttl=86400, symbol=symbol.upper())

    def earnings_calendar(self, days: int = 14, symbol: str | None = None) -> list[dict]:
        today = date.today()
        params = {"from": today.isoformat(), "to": (today + timedelta(days=days)).isoformat()}
        if symbol:
            params["symbol"] = symbol.upper()
        return (self._get("/calendar/earnings", ttl=3600, **params) or {}).get("earningsCalendar", [])

    def economic_calendar(self) -> list[dict]:  # premium on Finnhub; used only if your plan has it
        return (self._get("/calendar/economic", ttl=3600) or {}).get("economicCalendar", [])
