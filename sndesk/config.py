"""Configuration loading.

All settings live in ``config.toml`` next to ``SNDesk.py``. API keys go in the
``[keys]`` section of that file (which is git-ignored) and are never hard-coded.
Any value can also be overridden with an environment variable named
``SNDESK__SECTION__KEY`` (for example ``SNDESK__KEYS__FINNHUB``).
"""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

try:  # Python 3.11+
    import tomllib  # type: ignore[import-not-found]
except ModuleNotFoundError:  # pragma: no cover - Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, Any] = {
    "app": {
        "host": "127.0.0.1",
        "port": 8050,
        "open_browser": True,
        "data_dir": "data",
        "timezone": "Europe/Oslo",
        "risk_free_rate": 0.04,
        "benchmark": "SPY",
        "allow_remote": False,   # refuse to bind to anything but localhost unless true
        "allowed_hosts": [],     # extra Host header names accepted (default: localhost only)
    },
    "sec": {
        # The SEC requires a descriptive User-Agent with a contact e-mail.
        "user_agent": "SN Desk research tool your-email@example.com",
        "requests_per_second": 8,
    },
    "market_data": {
        # yahoo | stooq | alpaca | tiingo | polygon | twelve_data | alpha_vantage | synthetic
        "provider": "yahoo",
        "quote_ttl_seconds": 15,
        "bars_ttl_seconds": 900,
    },
    "paper": {
        "starting_cash": 100_000.0,
        "commission_per_share": 0.005,
        "commission_min": 1.0,
        "commission_max_pct": 0.01,
        "spread_bps": 5.0,
        "slippage_bps": 2.0,
        "impact_bps": 100.0,
        "max_participation": 0.10,
        "fill_when_market_closed": False,
    },
    "keys": {
        "finnhub": "",
        "fmp": "",
        "alpha_vantage": "",
        "tiingo": "",
        "twelve_data": "",
        "polygon": "",
        "fred": "",
        "alpaca_key_id": "",
        "alpaca_secret": "",
        "quiver": "",
        "unusual_whales": "",
        "openfigi": "",
        "anthropic": "",
        "reddit_client_id": "",
        "reddit_client_secret": "",
    },
    "ai": {"model": "claude-sonnet-5-5", "max_tokens": 2000, "max_filing_chars": 250_000},
    "alerts": {
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "discord_webhook": "",
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_user": "",
        "smtp_password": "",
        "email_from": "",
        "email_to": "",
        "default_channels": ["ui"],
    },
    "scheduler": {
        "enabled": True,
        "order_check_seconds": 15,
        "insider_feed_minutes": 5,
        "news_minutes": 10,
        "alerts_seconds": 60,
        "macro_minutes": 60,
        "morning_brief": "07:30",
        "morning_brief_enabled": True,
        "screener_refresh": "06:00",
    },
    "sources": {
        # Senate eFD: the site requires you to accept its terms of use yourself (see DATA_SOURCES.md).
        "senate_efd_accept_terms": False,
        "alpaca_news_stream": False,
        "crypto_stream": "",  # "binance" | "coinbase" | ""
        "crypto_stream_symbols": ["BTCUSDT", "ETHUSDT"],
    },
    "watchlist": {"symbols": ["SPY", "AAPL", "MSFT", "NVDA", "AMZN", "EQNR.OL"]},
    "screener": {"universe": "sp100", "extra_symbols": []},
}

PLACEHOLDER_UA = "your-email@example.com"


def _deep_merge(base: dict, override: dict) -> dict:
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _coerce(value: str, like: Any) -> Any:
    if isinstance(like, bool):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if isinstance(like, int):
        return int(value)
    if isinstance(like, float):
        return float(value)
    if isinstance(like, list):
        return [x.strip() for x in value.split(",") if x.strip()]
    return value


class Config:
    def __init__(self, data: dict, path: Path | None = None):
        self.data = data
        self.path = path

    # dotted access: cfg.get("paper.starting_cash")
    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def section(self, name: str) -> dict:
        return self.data.get(name, {})

    def key(self, name: str) -> str:
        return str(self.data.get("keys", {}).get(name, "") or "").strip()

    def has_key(self, *names: str) -> bool:
        return all(self.key(n) for n in names)

    @property
    def data_dir(self) -> Path:
        p = Path(self.get("app.data_dir", "data"))
        if not p.is_absolute():
            p = ROOT / p
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def sec_user_agent_ok(self) -> bool:
        ua = str(self.get("sec.user_agent", ""))
        return "@" in ua and PLACEHOLDER_UA not in ua


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> Config:
    data = copy.deepcopy(DEFAULTS)
    cfg_path = Path(path or os.environ.get("SNDESK_CONFIG") or ROOT / "config.toml")
    if cfg_path.exists():
        with open(cfg_path, "rb") as fh:
            _deep_merge(data, tomllib.load(fh))
    else:
        cfg_path = None  # type: ignore[assignment]
    # environment overrides: SNDESK__SECTION__KEY=value
    for env, value in os.environ.items():
        if not env.startswith("SNDESK__"):
            continue
        parts = env[len("SNDESK__"):].lower().split("__")
        if len(parts) != 2:
            continue
        section, key = parts
        like = DEFAULTS.get(section, {}).get(key, "")
        data.setdefault(section, {})[key] = _coerce(value, like)
    if overrides:
        _deep_merge(data, overrides)
    return Config(data, cfg_path)
