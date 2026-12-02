"""Shared HTTP client: per-host rate limiting, SQLite response cache, feed status.

If a request fails and an older cached copy exists, the stale copy is returned
so panels keep working when a source is temporarily down.
"""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from typing import Any
from urllib.parse import urlencode, urlparse

import requests

from .db import Database
from .feeds import FeedMonitor

log = logging.getLogger(__name__)

FOREVER = 10 * 365 * 86400
DEFAULT_UA = "SNDesk/1.0 (personal research tool)"


class SourceError(RuntimeError):
    """Raised when a data source cannot be reached and nothing is cached."""


class _RateLimiter:
    def __init__(self) -> None:
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, per_second: float) -> None:
        if per_second <= 0:
            return
        gap = 1.0 / per_second
        with self._lock:
            now = time.monotonic()
            nxt = max(now, self._last.get(host, 0.0) + gap)
            self._last[host] = nxt
        delay = nxt - time.monotonic()
        if delay > 0:
            time.sleep(delay)


class Http:
    RATE = {"www.sec.gov": 8, "data.sec.gov": 8, "efts.sec.gov": 5, "api.openfigi.com": 4,
            "api.coingecko.com": 0.4, "www.reddit.com": 1, "oauth.reddit.com": 1,
            "finnhub.io": 0.9, "www.alphavantage.co": 0.08}

    def __init__(self, db: Database, feeds: FeedMonitor, timeout: float = 20.0):
        self.db = db
        self.feeds = feeds
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": DEFAULT_UA})
        self._rl = _RateLimiter()
        self.offline = False  # set True in tests to forbid network

    # ------------------------------------------------------------------ cache
    @staticmethod
    def _key(method: str, url: str, params: dict | None, body: Any) -> str:
        raw = method + " " + url + "?" + urlencode(sorted((params or {}).items()), doseq=True)
        if body is not None:
            raw += " " + (body if isinstance(body, str) else json.dumps(body, sort_keys=True, default=str))
        return hashlib.sha256(raw.encode()).hexdigest()

    def _cache_get(self, key: str, allow_stale: bool = False) -> bytes | None:
        row = self.db.one("SELECT body, expires_at FROM http_cache WHERE key=?", (key,))
        if not row:
            return None
        if allow_stale or row["expires_at"] > time.time():
            return row["body"]
        return None

    def _cache_put(self, key: str, url: str, body: bytes, ttl: float) -> None:
        now = time.time()
        self.db.execute(
            "INSERT OR REPLACE INTO http_cache(key, url, fetched_at, expires_at, body) VALUES(?,?,?,?,?)",
            (key, url, now, now + ttl, body),
        )

    def purge_expired(self, older_than_days: int = 30) -> int:
        cutoff = time.time() - older_than_days * 86400
        cur = self.db.execute("DELETE FROM http_cache WHERE expires_at < ? AND fetched_at < ?", (time.time(), cutoff))
        return cur.rowcount

    # ---------------------------------------------------------------- request
    def request(
        self,
        url: str,
        *,
        feed: str,
        method: str = "GET",
        params: dict | None = None,
        headers: dict | None = None,
        data: Any = None,
        json_body: Any = None,
        ttl: float = 0,
        as_: str = "json",
        timeout: float | None = None,
        rate: float | None = None,
        session: requests.Session | None = None,
    ) -> Any:
        key = self._key(method, url, params, json_body if json_body is not None else data)
        if ttl:
            cached = self._cache_get(key)
            if cached is not None:
                return self._decode(cached, as_)
        if self.offline:
            stale = self._cache_get(key, allow_stale=True)
            if stale is not None:
                return self._decode(stale, as_)
            raise SourceError(f"{feed}: offline mode and no cached copy of {url}")
        host = urlparse(url).netloc
        self._rl.wait(host, rate if rate is not None else self.RATE.get(host, 10))
        try:
            resp = (session or self.session).request(
                method, url, params=params, headers=headers, data=data, json=json_body,
                timeout=timeout or self.timeout,
            )
            if resp.status_code == 429:
                time.sleep(2)
                resp = (session or self.session).request(
                    method, url, params=params, headers=headers, data=data, json=json_body,
                    timeout=timeout or self.timeout,
                )
            resp.raise_for_status()
            body = resp.content
            parsed = self._decode(body, as_)  # validate before caching
        except Exception as exc:  # network error, HTTP error, bad JSON
            msg = f"{type(exc).__name__}: {exc}"
            self.feeds.fail(feed, msg)
            stale = self._cache_get(key, allow_stale=True)
            if stale is not None:
                log.warning("%s failed, serving stale cache: %s", feed, msg)
                return self._decode(stale, as_)
            raise SourceError(f"{feed}: {msg}") from exc
        self.feeds.ok(feed)
        if ttl:
            self._cache_put(key, url, body, ttl)
        return parsed

    def get(self, url: str, **kw: Any) -> Any:
        return self.request(url, method="GET", **kw)

    def post(self, url: str, **kw: Any) -> Any:
        return self.request(url, method="POST", **kw)

    @staticmethod
    def _decode(body: bytes, as_: str) -> Any:
        if as_ == "json":
            return json.loads(body)
        if as_ == "text":
            return body.decode("utf-8", errors="replace")
        return body
