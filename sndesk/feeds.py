"""Feed freshness tracking for the data quality dashboard."""
from __future__ import annotations

from datetime import datetime

from .db import Database
from .util import iso, parse_dt, utcnow

# Expected refresh interval (seconds) per feed. Anything older than 2x is "stale".
EXPECTED = {
    "market_data": 300,
    "sec_edgar": 3600,
    "sec_form4_feed": 900,
    "news": 1800,
    "finnhub": 3600,
    "fmp": 86400,
    "fred": 86400,
    "treasury": 86400,
    "finra": 86400,
    "congress": 86400,
    "openfigi": 7 * 86400,
    "coingecko": 600,
    "sentiment": 3600,
    "international": 86400,
    "anthropic": 0,
    "alerts": 300,
    "scheduler": 600,
}


class FeedMonitor:
    def __init__(self, db: Database):
        self.db = db

    def ok(self, feed: str, detail: str | None = None) -> None:
        now = iso()
        self.db.execute(
            """INSERT INTO feed_status(feed, last_success, last_attempt, ok_count, detail)
               VALUES(?, ?, ?, 1, ?)
               ON CONFLICT(feed) DO UPDATE SET last_success=excluded.last_success,
                 last_attempt=excluded.last_attempt, ok_count=ok_count+1,
                 detail=COALESCE(excluded.detail, detail)""",
            (feed, now, now, detail),
        )

    def fail(self, feed: str, error: str) -> None:
        now = iso()
        self.db.execute(
            """INSERT INTO feed_status(feed, last_attempt, last_error, err_count)
               VALUES(?, ?, ?, 1)
               ON CONFLICT(feed) DO UPDATE SET last_attempt=excluded.last_attempt,
                 last_error=excluded.last_error, err_count=err_count+1""",
            (feed, now, str(error)[:500]),
        )

    def status(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM feed_status ORDER BY feed")
        now = utcnow()
        out = []
        for r in rows:
            base = r["feed"].split(":")[0]
            expected = EXPECTED.get(base, 3600)
            last_ok: datetime | None = parse_dt(r["last_success"])
            last_try: datetime | None = parse_dt(r["last_attempt"])
            age = (now - last_ok).total_seconds() if last_ok else None
            if last_ok is None:
                state = "error"
            elif last_try and last_ok < last_try and r["last_error"]:
                state = "error" if age and expected and age > 2 * expected else "degraded"
            elif expected and age is not None and age > 2 * expected:
                state = "stale"
            else:
                state = "fresh"
            out.append({**r, "age_seconds": age, "expected_seconds": expected, "state": state})
        return out
