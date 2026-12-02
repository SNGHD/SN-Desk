"""Jupyter helpers: ``from sndesk.notebook import *`` gives you the same data,
broker and analytics the terminal uses (same database, same cache)."""
from __future__ import annotations

import pandas as pd

from .analytics import insiders as _ins
from .analytics import portfolio as _pf
from .analytics import risk as _risk
from .backtest import STRATEGIES, BacktestEngine, Strategy, walk_forward  # noqa: F401
from .services import Services, get_services

__all__ = ["services", "prices", "closes", "quote", "insiders", "clusters", "risk_summary", "broker", "backtest",
           "STRATEGIES", "Strategy", "walk_forward", "BacktestEngine"]


def services(synthetic: bool = False) -> Services:
    if synthetic:
        from .config import load_config
        from . import services as _s
        s = Services(load_config(overrides={"market_data": {"provider": "synthetic"}}))
        _s.set_services(s)
        return s
    return get_services()


def prices(symbol: str, period: str = "1y", interval: str = "1d") -> pd.DataFrame:
    return services().md.get_bars(symbol, period=period, interval=interval)


def closes(symbols: list[str], period: str = "1y") -> pd.DataFrame:
    return services().md.get_closes(symbols, period=period, field_name="adj_close")


def quote(symbol: str):
    return services().md.get_quote(symbol)


def insiders(ticker: str, days: int = 365, download: bool = True) -> pd.DataFrame:
    s = services()
    if download and s.cfg.sec_user_agent_ok:
        s.edgar.form4_for_ticker(ticker)
    return _ins.load_transactions(s.db, ticker, days=days)


def clusters(days: int = 30) -> pd.DataFrame:
    return _ins.cluster_buys(services().db, days=days)


def risk_summary(symbol: str, period: str = "3y") -> dict:
    s = services()
    px = s.md.get_closes([symbol, "SPY"], period=period, field_name="adj_close")
    return _risk.summary(px[symbol.upper()], px.get("SPY"))


def broker():
    return services().broker


def backtest(strategy: str | Strategy, symbols: list[str], start: str = "2018-01-01", end: str | None = None, **params):
    s = services()
    strat = STRATEGIES[strategy](**params) if isinstance(strategy, str) else strategy
    return BacktestEngine(s.md, start, end, universe=symbols, costs=s.costs).run(strat)


optimize = _pf.optimize
