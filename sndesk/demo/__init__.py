"""Demo mode: run the whole terminal on invented data.

    python SNDesk.py --demo

Every company, ticker, index, price, insider, news item, fund and macro number in this mode is made up. It never
touches the network, never reads your ``config.toml`` or API keys, and uses its own throw-away database in
``data/demo/``. It exists so you can look at (and take screenshots of) SN Desk without showing anyone else's data.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from . import universe as U

if TYPE_CHECKING:
    from ..config import Config
    from ..services import Services

BANNER = ("DEMO DATA - every company, price, person and number on screen is invented. "
          "Not real market data, not investment advice.")
DEMO_PORT = 8051  # a different port keeps the browser's saved layout for your real terminal apart from the demo

# Panels that only make sense with real outside data or an outside service. Demo mode shows a note instead.
OFF = {
    "norway": "Not shown in demo mode: this panel is built from real Norges Bank, SSB and Oslo Børs data, and demo mode "
              "only uses invented numbers.",
    "international": "Not shown in demo mode: this panel is built from real ECB, IMF, World Bank and OECD data, and "
                     "demo mode only uses invented numbers.",
    "factors": "Not available in demo mode: factor analysis needs real ETF price history.",
    "ai": "The AI analyst is switched off in demo mode, because it would send text to an outside service.",
    "bonds": "Not available in demo mode: bond search uses a live OpenFIGI lookup.",
}

_saved: dict = {}


def default_layouts(layouts: dict) -> dict:
    """The default tabs, pointed at demo tickers."""
    tickers = {"Main": "NVRA", "Trading": "HLCN", "Insiders": "ZELV", "Research": "HLCN", "Markets": "NVRA", "Macro": "NVRA"}
    return {name: {**lay, "ticker": tickers.get(name, U.MAIN)} for name, lay in layouts.items()}


def demo_config(root: Path, port: int | None = None) -> "Config":
    """A config that ignores the user's config.toml (and so their API keys)."""
    from ..config import load_config
    data_dir = root / "data" / "demo"
    data_dir.mkdir(parents=True, exist_ok=True)
    cfg = load_config(data_dir / "none.toml", overrides={
        "app": {"data_dir": str(data_dir), "port": int(port or DEMO_PORT), "benchmark": "^DM500"},
        "market_data": {"provider": "synthetic"},
        "paper": {"fill_when_market_closed": True, "starting_cash": 100_000},
        "scheduler": {"enabled": False},
        "watchlist": {"symbols": U.WATCHLIST},
        "sec": {"user_agent": "SN Desk demo demo@example.com"},
    })
    cfg.data["keys"] = {k: "" for k in cfg.data.get("keys", {})}
    return cfg


def fresh_database(cfg: "Config") -> Path:
    """Demo data is rebuilt on every start, so remove any database left by the last run."""
    base = cfg.data_dir / "sndesk.db"
    for suffix in ("", "-wal", "-shm"):
        Path(str(base) + suffix).unlink(missing_ok=True)
    return base


def market_data(cfg, db, feeds, http):
    from ..marketdata.cached import CachedMarketData
    from .market import DemoMarketData
    return CachedMarketData(DemoMarketData(), db, feeds, quote_ttl=cfg.get("market_data.quote_ttl_seconds", 15),
                            bars_ttl=cfg.get("market_data.bars_ttl_seconds", 900))


def prepare(s: "Services") -> dict:
    """Switch the process into demo mode and fill the database. Undo with ``teardown()`` (tests do)."""
    from .. import universe as G
    from .. import view
    from ..sources import research, sec
    from . import fakeyf, seed

    _saved["universe"] = {n: dict(getattr(G, n)) for n in ("INDICES", "SECTORS", "FX", "COMMODITIES", "FUTURES", "CRYPTO")}
    _saved["sp100"] = list(G.SP100)
    _saved["whales"] = dict(sec.WHALES)
    _saved["yf"] = sys.modules.get("yfinance")
    for n in ("INDICES", "SECTORS", "FX", "COMMODITIES", "FUTURES", "CRYPTO"):
        d = getattr(G, n)
        d.clear()
        d.update(getattr(U, n))
    G.SP100[:] = U.TICKERS
    sec.WHALES.clear()
    sec.WHALES.update({k: v for k, v in U.FUNDS.items()})
    fakeyf.install(s.md.inner)
    research._memo.clear()
    view.DEMO_SOURCE = "demo data (invented)"
    return seed.seed_all(s)


def teardown() -> None:
    """Undo ``prepare`` (used by the tests so demo mode cannot leak into other tests)."""
    from .. import universe as G
    from .. import view
    from ..sources import research, sec
    if not _saved:
        return
    for n, d in _saved["universe"].items():
        t = getattr(G, n)
        t.clear()
        t.update(d)
    G.SP100[:] = _saved["sp100"]
    sec.WHALES.clear()
    sec.WHALES.update(_saved["whales"])
    if _saved["yf"] is not None:
        sys.modules["yfinance"] = _saved["yf"]
    else:
        sys.modules.pop("yfinance", None)
    research._memo.clear()
    view.DEMO_SOURCE = None
    _saved.clear()
