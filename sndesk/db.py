"""Local SQLite database: cached data, the paper portfolio, journal, alerts, layouts."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

-- ---------- paper trading ----------
CREATE TABLE IF NOT EXISTS accounts (
    name TEXT PRIMARY KEY,
    starting_cash REAL NOT NULL,
    cash REAL NOT NULL,
    realized_pnl REAL NOT NULL DEFAULT 0,
    commissions REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    order_type TEXT NOT NULL,
    limit_price REAL,
    stop_price REAL,
    tif TEXT NOT NULL DEFAULT 'day',
    status TEXT NOT NULL,
    filled_qty REAL NOT NULL DEFAULT 0,
    avg_fill_price REAL,
    triggered INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    note TEXT,
    reject_reason TEXT,
    status_detail TEXT
);
CREATE INDEX IF NOT EXISTS ix_orders_acct ON orders(account, status);
CREATE TABLE IF NOT EXISTS fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL,
    account TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    qty REAL NOT NULL,
    price REAL NOT NULL,
    commission REAL NOT NULL,
    slippage_cost REAL NOT NULL DEFAULT 0,
    ts TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_fills_acct ON fills(account, symbol, ts);
CREATE TABLE IF NOT EXISTS positions (
    account TEXT NOT NULL,
    symbol TEXT NOT NULL,
    qty REAL NOT NULL,
    avg_cost REAL NOT NULL,
    realized_pnl REAL NOT NULL DEFAULT 0,
    opened_at TEXT,
    PRIMARY KEY (account, symbol)
);
CREATE TABLE IF NOT EXISTS balance_history (
    account TEXT NOT NULL,
    ts TEXT NOT NULL,
    cash REAL NOT NULL,
    market_value REAL NOT NULL,
    equity REAL NOT NULL,
    PRIMARY KEY (account, ts)
);
CREATE TABLE IF NOT EXISTS journal (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL,
    order_id INTEGER,
    symbol TEXT,
    ts TEXT NOT NULL,
    setup TEXT,
    why TEXT,
    mistakes TEXT,
    tags TEXT,
    rating INTEGER,
    review TEXT
);

-- ---------- data cache ----------
CREATE TABLE IF NOT EXISTS http_cache (
    key TEXT PRIMARY KEY,
    url TEXT,
    fetched_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    body BLOB
);
CREATE TABLE IF NOT EXISTS feed_status (
    feed TEXT PRIMARY KEY,
    last_success TEXT,
    last_attempt TEXT,
    last_error TEXT,
    ok_count INTEGER NOT NULL DEFAULT 0,
    err_count INTEGER NOT NULL DEFAULT 0,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS bars (
    symbol TEXT NOT NULL,
    interval TEXT NOT NULL,
    ts TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL, adj_close REAL,
    volume REAL, dividends REAL, splits REAL,
    source TEXT,
    PRIMARY KEY (symbol, interval, ts)
);

-- ---------- insider & ownership ----------
CREATE TABLE IF NOT EXISTS insider_tx (
    accession TEXT NOT NULL,
    seq INTEGER NOT NULL,
    form TEXT,
    ticker TEXT,
    issuer_cik TEXT,
    issuer_name TEXT,
    owner_cik TEXT,
    owner_name TEXT,
    is_director INTEGER, is_officer INTEGER, is_ten_pct INTEGER, is_other INTEGER,
    officer_title TEXT,
    role TEXT,
    security TEXT,
    tx_date TEXT,
    filed_at TEXT,
    code TEXT,
    acq_disp TEXT,
    shares REAL,
    price REAL,
    value REAL,
    owned_after REAL,
    direct TEXT,
    is_10b5_1 INTEGER,
    footnotes TEXT,
    noise_reason TEXT,
    url TEXT,
    PRIMARY KEY (accession, seq)
);
CREATE INDEX IF NOT EXISTS ix_insider_ticker ON insider_tx(ticker, tx_date);
CREATE INDEX IF NOT EXISTS ix_insider_filed ON insider_tx(filed_at);
CREATE INDEX IF NOT EXISTS ix_insider_owner ON insider_tx(owner_cik);
CREATE TABLE IF NOT EXISTS filings (
    accession TEXT PRIMARY KEY,
    cik TEXT, ticker TEXT, company TEXT, form TEXT,
    filed_at TEXT, report_date TEXT, items TEXT, url TEXT, title TEXT
);
CREATE INDEX IF NOT EXISTS ix_filings_ticker ON filings(ticker, filed_at);
CREATE TABLE IF NOT EXISTS holdings_13f (
    filer_cik TEXT NOT NULL,
    period TEXT NOT NULL,
    cusip TEXT NOT NULL,
    put_call TEXT NOT NULL DEFAULT '',
    issuer TEXT, title_class TEXT,
    value REAL, shares REAL,
    PRIMARY KEY (filer_cik, period, cusip, put_call)
);
CREATE TABLE IF NOT EXISTS cusip_map (cusip TEXT PRIMARY KEY, ticker TEXT, name TEXT, figi TEXT);
CREATE TABLE IF NOT EXISTS congress_trades (
    id TEXT PRIMARY KEY,
    chamber TEXT, member TEXT, filed_at TEXT, tx_date TEXT,
    ticker TEXT, asset TEXT, tx_type TEXT, amount TEXT, owner TEXT,
    url TEXT, source TEXT
);
CREATE INDEX IF NOT EXISTS ix_congress_ticker ON congress_trades(ticker);
CREATE TABLE IF NOT EXISTS short_volume (
    date TEXT NOT NULL, symbol TEXT NOT NULL,
    short_volume REAL, short_exempt REAL, total_volume REAL,
    PRIMARY KEY (date, symbol)
);

-- ---------- research ----------
CREATE TABLE IF NOT EXISTS news (
    id TEXT PRIMARY KEY,
    ticker TEXT, ts TEXT, headline TEXT, source TEXT, url TEXT,
    summary TEXT, sentiment REAL, provider TEXT
);
CREATE INDEX IF NOT EXISTS ix_news_ticker ON news(ticker, ts);
CREATE TABLE IF NOT EXISTS supply_chain (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL, related TEXT NOT NULL, relation TEXT NOT NULL,
    note TEXT, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS credit_ratings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    issuer TEXT NOT NULL, ticker TEXT, agency TEXT, rating TEXT,
    outlook TEXT, date TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS ai_cache (key TEXT PRIMARY KEY, created_at TEXT, model TEXT, output TEXT);
CREATE TABLE IF NOT EXISTS screener_metrics (
    ticker TEXT PRIMARY KEY, asof TEXT, data TEXT
);

-- ---------- UI / alerts ----------
CREATE TABLE IF NOT EXISTS watchlist (symbol TEXT PRIMARY KEY, added_at TEXT);
CREATE TABLE IF NOT EXISTS layouts (name TEXT PRIMARY KEY, data TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL, symbol TEXT, params TEXT, channels TEXT,
    active INTEGER NOT NULL DEFAULT 1, created_at TEXT, last_triggered TEXT,
    once INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS alert_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id INTEGER, ts TEXT, message TEXT, channels TEXT, ok INTEGER
);
"""


class Database:
    """Thin thread-safe wrapper around one SQLite connection (WAL mode)."""

    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, timeout=30, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        with self._lock:
            if self.path != ":memory:":
                self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.executescript(SCHEMA)
        self._in_tx = threading.local()

    # ------------------------------------------------------------------ basics
    def execute(self, sql: str, params: Iterable[Any] | dict = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def executemany(self, sql: str, rows: Iterable[Iterable[Any]]) -> None:
        with self._lock:
            if getattr(self._in_tx, "depth", 0):
                self.conn.executemany(sql, rows)
            else:
                self.conn.execute("BEGIN")
                try:
                    self.conn.executemany(sql, rows)
                    self.conn.execute("COMMIT")
                except Exception:
                    self.conn.execute("ROLLBACK")
                    raise

    def query(self, sql: str, params: Iterable[Any] | dict = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: Iterable[Any] | dict = ()) -> dict | None:
        with self._lock:
            row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None

    def scalar(self, sql: str, params: Iterable[Any] | dict = (), default: Any = None) -> Any:
        with self._lock:
            row = self.conn.execute(sql, params).fetchone()
        return row[0] if row and row[0] is not None else default

    def df(self, sql: str, params: Iterable[Any] | dict = ()) -> pd.DataFrame:
        rows = self.query(sql, params)
        return pd.DataFrame(rows)

    @contextmanager
    def transaction(self):
        """Serialises writers; nested use inside the same thread is allowed."""
        with self._lock:
            depth = getattr(self._in_tx, "depth", 0)
            if depth == 0:
                self.conn.execute("BEGIN IMMEDIATE")
            self._in_tx.depth = depth + 1
            try:
                yield self
            except Exception:
                self._in_tx.depth = depth
                if depth == 0:
                    self.conn.execute("ROLLBACK")
                raise
            else:
                self._in_tx.depth = depth
                if depth == 0:
                    self.conn.execute("COMMIT")

    # ------------------------------------------------------------- key/value
    def kv_get(self, key: str, default: Any = None) -> Any:
        v = self.scalar("SELECT value FROM settings WHERE key=?", (key,))
        return default if v is None else json.loads(v)

    def kv_set(self, key: str, value: Any) -> None:
        self.execute(
            "INSERT INTO settings(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value)),
        )

    def close(self) -> None:
        with self._lock:
            self.conn.close()
