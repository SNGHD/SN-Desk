"""Background scheduler: refreshes data, works open paper orders, checks alerts, sends the brief."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from apscheduler.schedulers.background import BackgroundScheduler

from .util import market_is_open

if TYPE_CHECKING:
    from .services import Services

log = logging.getLogger(__name__)


def _job(s: "Services", name: str, fn):
    def run():
        try:
            fn()
            s.feeds.ok(f"scheduler:{name}")
        except Exception as exc:
            log.warning("job %s failed: %s", name, exc)
            s.feeds.fail(f"scheduler:{name}", str(exc))
    run.__name__ = name
    return run


def build_scheduler(s: "Services") -> BackgroundScheduler:
    c = s.cfg.section("scheduler")
    tz = s.cfg.get("app.timezone", "Europe/Oslo")
    sch = BackgroundScheduler(timezone=tz, job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 120})

    def orders():
        if s.broker.get_orders("open"):
            n = s.broker.process_open_orders()
            if n:
                s.bus.publish("portfolio", {"fills": n})

    def snapshot():
        if market_is_open() or not s.broker.balance_history():
            s.broker.snapshot_balance()

    def insider_feed():
        if s.cfg.sec_user_agent_ok:
            n = s.edgar.ingest_current_form4(100)
            if n:
                s.bus.publish("insiders", {"new_filings": n})

    def watch_news():
        from .sources import news
        for t in s.watchlist():
            news.refresh(s, t)
        s.bus.publish("news", {"refresh": True})

    def alerts():
        from .alerts import rules
        rules.check_all(s)

    def brief():
        from .reports import brief as b
        b.run(s, send=True)

    def screener():
        from .analytics import screener as sc
        sc.refresh_universe(s)

    def macro():
        from .sources import macro as m
        m.yield_curve_history(s.http, s.fred, 1)
        s.fred.many(m.CREDIT_SPREADS)

    def congress():
        from .sources.congress import Congress
        Congress(s.http, s.cfg, s.db).refresh()

    def housekeeping():
        s.http.purge_expired(30)

    sch.add_job(_job(s, "orders", orders), "interval", seconds=int(c.get("order_check_seconds", 15)), id="orders")
    sch.add_job(_job(s, "balance_snapshot", snapshot), "interval", minutes=5, id="balance_snapshot")
    sch.add_job(_job(s, "expire_day_orders", s.broker.expire_day_orders), "cron", day_of_week="mon-fri", hour=16,
                minute=1, timezone="America/New_York", id="expire_day_orders")
    sch.add_job(_job(s, "eod_snapshot", s.broker.snapshot_balance), "cron", day_of_week="mon-fri", hour=16, minute=5,
                timezone="America/New_York", id="eod_snapshot")
    sch.add_job(_job(s, "insider_feed", insider_feed), "interval", minutes=int(c.get("insider_feed_minutes", 5)),
                id="insider_feed")
    sch.add_job(_job(s, "news", watch_news), "interval", minutes=int(c.get("news_minutes", 10)), id="news")
    sch.add_job(_job(s, "alerts", alerts), "interval", seconds=int(c.get("alerts_seconds", 60)), id="alerts")
    sch.add_job(_job(s, "macro", macro), "interval", minutes=int(c.get("macro_minutes", 60)), id="macro")
    sch.add_job(_job(s, "congress", congress), "interval", hours=12, id="congress")
    sch.add_job(_job(s, "housekeeping", housekeeping), "cron", hour=3, minute=17, id="housekeeping")
    hh, mm = (str(c.get("screener_refresh", "06:00")) + ":00").split(":")[:2]
    sch.add_job(_job(s, "screener", screener), "cron", hour=int(hh), minute=int(mm), id="screener")
    if c.get("morning_brief_enabled", True):
        bh, bm = (str(c.get("morning_brief", "07:30")) + ":00").split(":")[:2]
        sch.add_job(_job(s, "morning_brief", brief), "cron", day_of_week="mon-fri", hour=int(bh), minute=int(bm),
                    id="morning_brief")

    # optional live streams
    src = s.cfg.section("sources")
    if src.get("alpaca_news_stream") and s.cfg.has_key("alpaca_key_id", "alpaca_secret"):
        from .sources.news import AlpacaNewsStream
        AlpacaNewsStream(s).start()
    if src.get("crypto_stream"):
        from .sources.crypto import CryptoStream
        CryptoStream(s, src["crypto_stream"], list(src.get("crypto_stream_symbols") or [])).start()
    return sch


def run_now(s: "Services", job_id: str) -> bool:
    if not s.scheduler:
        return False
    job = s.scheduler.get_job(job_id)
    if not job:
        return False
    job.func()
    return True
