"""Application container: builds config, database, data clients, broker and scheduler once."""
from __future__ import annotations

import logging
import threading
from functools import cached_property

from .broker import CostModel, SimulatedBroker
from .config import ROOT, Config, load_config
from .db import Database
from .events import EventBus
from .feeds import FeedMonitor
from .journal import Journal
from .log import setup_logging
from .marketdata import make_market_data, make_provider
from .netio import Http

log = logging.getLogger(__name__)


class Services:
    def __init__(self, cfg: Config | None = None, db_path: str | None = None, offline: bool = False,
                 demo: bool = False):
        self.demo = demo  # demo mode: invented data only, see sndesk/demo
        offline = offline or demo
        self.cfg = cfg or load_config()
        setup_logging(self.cfg.data_dir / "logs")
        self.db = Database(db_path or self.cfg.data_dir / "sndesk.db")
        self.feeds = FeedMonitor(self.db)
        self.bus = EventBus()
        self.http = Http(self.db, self.feeds)
        self.http.offline = offline
        if demo:
            from . import demo as demo_mode
            self.md = demo_mode.market_data(self.cfg, self.db, self.feeds, self.http)
        else:
            self.md = make_market_data(self.cfg, self.db, self.feeds, self.http)
        self.costs = CostModel.from_config(self.cfg.section("paper"))
        self.broker = SimulatedBroker(
            self.db, self.md, costs=self.costs, account="paper",
            starting_cash=float(self.cfg.get("paper.starting_cash", 100_000)), bus=self.bus,
            fill_when_closed=bool(self.cfg.get("paper.fill_when_market_closed", False)),
            check_interval_s=float(self.cfg.get("scheduler.order_check_seconds", 15)))
        self.journal = Journal(self.db, "paper")
        self.replay = None  # current ReplaySession, if any
        self.scheduler = None
        self._seed_watchlist()
        if demo:
            from . import demo as demo_mode
            demo_mode.prepare(self)

    # ------------------------------------------------------------ clients
    @cached_property
    def provider(self):
        """Raw (uncached) market data provider - used for intraday replay downloads."""
        if self.demo:
            return self.md.inner
        return make_provider(self.cfg, self.http)

    @cached_property
    def edgar(self):
        if self.demo:
            from .demo.sources import DemoEdgar
            return DemoEdgar(self.http, self.cfg, self.db)
        from .sources.sec import Edgar
        return Edgar(self.http, self.cfg, self.db)

    @cached_property
    def figi(self):
        if self.demo:
            from .demo.sources import DemoFigi
            return DemoFigi()
        from .sources.openfigi import OpenFigi
        return OpenFigi(self.http, self.cfg, self.db)

    @cached_property
    def fred(self):
        if self.demo:
            from .demo.sources import DemoFred
            return DemoFred()
        from .sources.macro import Fred
        return Fred(self.http, self.cfg)

    @cached_property
    def finnhub(self):
        from .sources.finnhub import Finnhub
        return Finnhub(self.http, self.cfg)

    @cached_property
    def fmp(self):
        from .sources.fmp import FMP
        return FMP(self.http, self.cfg)

    @cached_property
    def ai(self):
        from .ai.analyst import AIAnalyst
        return AIAnalyst(self)

    # ---------------------------------------------------------- watchlist
    def _seed_watchlist(self) -> None:
        if self.db.scalar("SELECT COUNT(*) FROM watchlist", default=0) == 0 and not self.db.kv_get("watchlist_seeded"):
            from .util import iso
            for s in self.cfg.get("watchlist.symbols", []):
                self.db.execute("INSERT OR IGNORE INTO watchlist(symbol, added_at) VALUES(?,?)", (s.upper(), iso()))
            self.db.kv_set("watchlist_seeded", True)

    def watchlist(self) -> list[str]:
        return [r["symbol"] for r in self.db.query("SELECT symbol FROM watchlist ORDER BY added_at, symbol")]

    @property
    def plugins_dir(self):
        return ROOT / "plugins"

    @property
    def reports_dir(self):
        d = self.cfg.data_dir / "reports"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def start_scheduler(self) -> None:
        if self.scheduler or not self.cfg.get("scheduler.enabled", True):
            return
        from .scheduler import build_scheduler
        self.scheduler = build_scheduler(self)
        self.scheduler.start()

    def shutdown(self) -> None:
        if self.scheduler:
            try:
                self.scheduler.shutdown(wait=False)
            except Exception:
                pass


_instance: Services | None = None
_lock = threading.Lock()


def get_services(**kw) -> Services:
    global _instance
    with _lock:
        if _instance is None:
            _instance = Services(**kw)
        return _instance


def set_services(s: Services | None) -> None:
    global _instance
    _instance = s
