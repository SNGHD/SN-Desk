"""Financial Modeling Prep (free key): fundamentals, price-target consensus, analyst grades."""
from __future__ import annotations

import pandas as pd

from ..config import Config
from ..netio import Http, SourceError

BASE = "https://financialmodelingprep.com/stable"


class FMP:
    def __init__(self, http: Http, cfg: Config):
        self.http = http
        self.cfg = cfg

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.key("fmp"))

    def _get(self, path: str, ttl: float = 6 * 3600, **params):
        if not self.enabled:
            raise SourceError("fmp: add a key to [keys] fmp in config.toml")
        params["apikey"] = self.cfg.key("fmp")
        return self.http.get(f"{BASE}/{path}", feed="fmp", params=params, ttl=ttl)

    def statement(self, symbol: str, kind: str = "income-statement", period: str = "annual", limit: int = 5) -> pd.DataFrame:
        js = self._get(kind, symbol=symbol.upper(), period=period, limit=limit)
        df = pd.DataFrame(js or [])
        if df.empty:
            return df
        return df.set_index("date").T

    def ratios(self, symbol: str) -> dict:
        js = self._get("ratios-ttm", symbol=symbol.upper())
        return (js or [{}])[0]

    def price_target_consensus(self, symbol: str) -> dict:
        js = self._get("price-target-consensus", symbol=symbol.upper())
        return (js or [{}])[0]

    def grades(self, symbol: str) -> pd.DataFrame:
        return pd.DataFrame(self._get("grades", symbol=symbol.upper()) or [])
