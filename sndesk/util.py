"""Small shared helpers: time, market hours, JSON conversion, number parsing."""
from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

NY = ZoneInfo("America/New_York")
UTC = timezone.utc

# NYSE full-day holidays (extend as needed).
NYSE_HOLIDAYS = {
    date(2025, 1, 1), date(2025, 1, 9), date(2025, 1, 20), date(2025, 2, 17), date(2025, 4, 18),
    date(2025, 5, 26), date(2025, 6, 19), date(2025, 7, 4), date(2025, 9, 1), date(2025, 11, 27),
    date(2025, 12, 25),
    date(2026, 1, 1), date(2026, 1, 19), date(2026, 2, 16), date(2026, 4, 3), date(2026, 5, 25),
    date(2026, 6, 19), date(2026, 7, 3), date(2026, 9, 7), date(2026, 11, 26), date(2026, 12, 25),
    date(2027, 1, 1), date(2027, 1, 18), date(2027, 2, 15), date(2027, 3, 26), date(2027, 5, 31),
    date(2027, 6, 18), date(2027, 7, 5), date(2027, 9, 6), date(2027, 11, 25), date(2027, 12, 24),
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(UTC).isoformat(timespec="seconds")


def parse_dt(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    try:
        ts = pd.Timestamp(value)
    except (ValueError, TypeError):
        return None
    if pd.isna(ts):
        return None
    if ts.tzinfo is None:
        ts = ts.tz_localize(UTC)
    return ts.to_pydatetime()


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in NYSE_HOLIDAYS


def market_is_open(now: datetime | None = None) -> bool:
    now = (now or utcnow()).astimezone(NY)
    if not is_trading_day(now.date()):
        return False
    return time(9, 30) <= now.time() < time(16, 0)


def market_status(now: datetime | None = None) -> str:
    now = (now or utcnow()).astimezone(NY)
    if not is_trading_day(now.date()):
        return "CLOSED"
    t = now.time()
    if time(4, 0) <= t < time(9, 30):
        return "PRE"
    if time(9, 30) <= t < time(16, 0):
        return "OPEN"
    if time(16, 0) <= t < time(20, 0):
        return "POST"
    return "CLOSED"


def last_trading_day(d: date | None = None) -> date:
    d = d or utcnow().astimezone(NY).date()
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def business_days_back(n: int, end: date | None = None) -> list[date]:
    d = end or utcnow().astimezone(NY).date()
    out: list[date] = []
    while len(out) < n:
        if is_trading_day(d):
            out.append(d)
        d -= timedelta(days=1)
    return out


def jsonable(obj: Any) -> Any:
    """Convert pandas/numpy/datetime objects into plain JSON types (NaN -> None)."""
    if obj is None or isinstance(obj, (str, bool)):
        return obj
    if isinstance(obj, (int,)) and not isinstance(obj, bool):
        return obj
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        f = float(obj)
        return None if (math.isnan(f) or math.isinf(f)) else f
    if isinstance(obj, np.bool_):
        return bool(obj)
    if isinstance(obj, (pd.Timestamp, datetime)):
        if pd.isna(obj):
            return None
        return obj.isoformat()
    if isinstance(obj, date):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [jsonable(v) for v in obj]
    if isinstance(obj, pd.Series):
        return jsonable(obj.to_dict())
    if isinstance(obj, pd.DataFrame):
        return jsonable(obj.to_dict(orient="records"))
    if isinstance(obj, np.ndarray):
        return jsonable(obj.tolist())
    try:
        if pd.isna(obj):
            return None
    except (TypeError, ValueError):
        pass
    return str(obj)


_SUFFIX = {"K": 1e3, "M": 1e6, "B": 1e9, "T": 1e12}


def parse_number(text: str) -> float:
    """'$1.5B' -> 1.5e9, '250k' -> 250000, '12%' -> 0.12"""
    s = str(text).strip().replace(",", "").replace("$", "")
    pct = s.endswith("%")
    if pct:
        s = s[:-1]
    mult = 1.0
    if s and s[-1].upper() in _SUFFIX:
        mult = _SUFFIX[s[-1].upper()]
        s = s[:-1]
    val = float(s) * mult
    return val / 100 if pct else val


def expand_number_suffixes(expr: str) -> str:
    """Rewrite '$1B' / '500M' / '2.5k' inside an expression into plain numbers."""
    def repl(m: re.Match) -> str:
        return repr(float(m.group(1)) * _SUFFIX[m.group(2).upper()])
    expr = expr.replace("$", "")
    return re.sub(r"(?<![A-Za-z_])(\d+(?:\.\d+)?)([kKmMbBtT])(?![A-Za-z_])", repl, expr)


def safe_float(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def is_ticker(token: str) -> bool:
    return bool(re.fullmatch(r"[\^A-Z0-9][A-Z0-9.\-=^]{0,14}", token.upper())) and not token.isdigit()
