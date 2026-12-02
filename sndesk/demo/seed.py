"""Fill a fresh demo database with invented rows: insider trades, news, congress trades, a paper account and a journal."""
from __future__ import annotations

import zlib
from datetime import date, datetime, time, timedelta, timezone

import numpy as np
import pandas as pd

from ..sources import news as newsmod
from ..sources.sec import role_of
from ..util import iso
from . import universe as U


def _rng(*parts) -> np.random.RandomState:
    return np.random.RandomState(zlib.crc32("|".join(map(str, parts)).encode()) & 0x7FFFFFFF)


def _close_on(s, ticker: str, d: date) -> float:
    df = s.md.inner.daily(ticker)
    sub = df[df.index.date <= d]
    return float((sub if not sub.empty else df)["close"].iloc[-1])


def _cik(ticker: str) -> str:
    return str(9_000_000_000 + zlib.crc32(ticker.encode()) % 900_000_000)


def _person(ticker: str, slot: str) -> tuple[str, str]:
    """A made-up name; different slots at one company get different surnames."""
    k = list(ROLES).index(slot)
    base = zlib.crc32(ticker.encode())
    first = zlib.crc32(f"{ticker}|{slot}|first".encode()) % len(U.FIRST)
    name = f"{U.LAST[(base + 7 * k) % len(U.LAST)]} {U.FIRST[first]}"
    return name, str(9_500_000_000 + zlib.crc32(f"{ticker}|{slot}".encode()) % 400_000_000)


ROLES = {  # slot -> (officer title, is_director, is_officer, is_ten)
    "ceo": ("Chief Executive Officer", 1, 1, 0), "cfo": ("Chief Financial Officer", 0, 1, 0),
    "coo": ("Chief Operating Officer", 0, 1, 0), "officer": ("SVP, Operations", 0, 1, 0),
    "dir1": (None, 1, 0, 0), "dir2": (None, 1, 0, 0), "dir3": (None, 1, 0, 0), "ten": (None, 0, 0, 1),
}


def _tx(s, co: U.Company, slot: str, code: str, tx_day: date, value: float, n: int, filed_lag: int = 2,
        planned: bool = False, owner: tuple[str, str] | None = None) -> dict:
    title, d, o, t = ROLES[slot]
    name, cik = owner or _person(co.ticker, slot)
    price = _close_on(s, co.ticker, tx_day)
    shares = max(100, round(value / price / 100) * 100)
    filed = min(tx_day + timedelta(days=filed_lag), date.today())
    filed_at = datetime.combine(filed, time(int(_rng(co.ticker, slot, tx_day).randint(14, 23)), 12), tzinfo=timezone.utc)
    filed_at = min(filed_at, datetime.now(timezone.utc) - timedelta(minutes=20 + int(_rng(co.ticker, slot).randint(0, 200))))
    held = shares * float(_rng(co.ticker, slot, "held").uniform(4, 22))
    return {"accession": f"DEMO-{co.ticker}-{n:05d}", "seq": 0, "form": "4", "ticker": co.ticker, "issuer_cik": _cik(co.ticker),
            "issuer_name": co.name, "owner_cik": cik, "owner_name": name, "is_director": d, "is_officer": o, "is_ten_pct": t,
            "is_other": 0, "officer_title": title, "role": role_of(title, d, o, t), "security": "Common Stock",
            "tx_date": tx_day.isoformat(), "filed_at": iso(filed_at), "code": code, "acq_disp": "A" if code == "P" else "D",
            "shares": float(shares), "price": round(price, 4), "value": round(shares * price, 2),
            "owned_after": float(round(held if code == "P" else max(held - shares, 0))), "direct": "D",
            "is_10b5_1": 1 if planned else 0, "footnotes": None, "noise_reason": None, "url": ""}


def seed_insiders(s) -> int:
    today = date.today()
    n = 0
    rows: list[dict] = []

    def add(co, slot, code, days_ago, value, **kw):
        nonlocal n
        n += 1
        rows.append(_tx(s, U.BY_TICKER[co], slot, code, today - timedelta(days=days_ago), value, n, **kw))

    # a quiet history for every company (mostly scheduled selling, an occasional purchase)
    for co in U.COMPANIES:
        r = _rng("hist", co.ticker)
        for k in range(int(r.randint(3, 7))):
            slot = ["ceo", "cfo", "coo", "officer", "dir1", "dir2"][int(r.randint(0, 6))]
            code = "P" if r.rand() < 0.18 else "S"
            add(co.ticker, slot, code, int(r.randint(25, 360)), float(r.uniform(40_000, 900_000)) if code == "S" else float(r.uniform(15_000, 120_000)),
                planned=bool(code == "S" and r.rand() < 0.6))
    # the main demo ticker: steady selling through the year plus one purchase
    for days, slot, val in [(330, "cfo", 1_900_000), (270, "ceo", 4_200_000), (205, "dir1", 640_000), (150, "ceo", 3_600_000),
                            (96, "coo", 1_150_000), (63, "cfo", 2_050_000), (31, "ceo", 5_400_000)]:
        add("NVRA", slot, "S", days, val, planned=True)
    add("NVRA", "dir2", "P", 188, 180_000)
    # a cluster of purchases at one company (three different insiders within two weeks)
    for days, slot, val in [(23, "ceo", 148_000), (19, "cfo", 92_000), (16, "dir1", 61_000)]:
        add("ZELV", slot, "P", days, val)
    # the last week, for the live feed
    for co, slot, code, days, val, lag in [
        ("LMNR", "dir1", "P", 2, 68_000, 1), ("TRFX", "ceo", "P", 3, 212_000, 1), ("QNTX", "officer", "S", 2, 1_400_000, 1),
        ("WSTR", "ten", "S", 1, 9_800_000, 1), ("CRSB", "dir2", "P", 4, 41_000, 1), ("KYTE", "dir1", "P", 5, 26_000, 1),
        ("HLCN", "cfo", "S", 3, 3_100_000, 1), ("BLWK", "dir3", "P", 6, 88_000, 1), ("AVLN", "officer", "S", 4, 520_000, 1),
        ("GRVY", "dir1", "P", 6, 15_000, 0), ("PXLR", "ceo", "S", 3, 2_400_000, 1), ("MDHL", "coo", "S", 5, 760_000, 1)]:
        owner = (U.FUNDS["REDWILLOW"][0].replace(" (DEMO)", ""), U.FUNDS["REDWILLOW"][1]) if slot == "ten" else None
        add(co, slot, code, days, val, filed_lag=lag, owner=owner)
    s.edgar._store_insider(rows)
    return len(rows)


def seed_news(s) -> int:
    from ..sources import news as nm
    total = 0
    for co in U.COMPANIES:
        for fn in (nm.from_yahoo, nm.from_8k):
            total += nm.store(s, fn(s, co.ticker))
    s.feeds.ok("news")
    return total


def seed_congress(s) -> int:
    rows = []
    amounts = ["$1,001 - $15,000", "$15,001 - $50,000", "$50,001 - $100,000", "$100,001 - $250,000"]
    for i in range(14):
        r = _rng("congress", i)
        chamber, member = U.CONGRESS_MEMBERS[i % len(U.CONGRESS_MEMBERS)]
        first = ["ZELV", "NVRA", "ZELV", "HLCN", "NVRA", "ZELV"]  # make sure the linked demo tickers have some
        co = U.BY_TICKER[first[i]] if i < len(first) else U.COMPANIES[int(r.randint(0, len(U.COMPANIES)))]
        tx = date.today() - timedelta(days=int(r.randint(8, 70)))
        filed = tx + timedelta(days=int(r.randint(12, 40)))
        filed = min(filed, date.today() - timedelta(days=1))
        rows.append((f"demo-congress-{i}", chamber, member, filed.isoformat(), tx.isoformat(), co.ticker, f"{co.name} - Common Stock",
                     "Purchase" if r.rand() < 0.55 else "Sale", amounts[int(r.randint(0, len(amounts)))],
                     ["Self", "Spouse", "Joint"][int(r.randint(0, 3))], "", "demo"))
    s.db.executemany("INSERT OR REPLACE INTO congress_trades(id, chamber, member, filed_at, tx_date, ticker, asset, tx_type,"
                     " amount, owner, url, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    return len(rows)


def seed_screener(s) -> int:
    from ..analytics import screener
    return screener.refresh_universe(s, U.TICKERS, fetch_insiders=False)


# ---------------------------------------------------------------------------------------- paper account
TRADES = [  # days ago, symbol, side, qty, setup, why, tags, rating, mistake
    (74, "HLCN", "buy", 40, "Breakout", "Closed above the prior high on rising volume. Exit if it closes back under the breakout level.", "breakout,software", 4, None),
    (61, "NVRA", "buy", 120, "Pullback", "Pullback to the 50-day average on lighter volume. Stop under the last swing low, risk about 1% of the account.", "pullback,semis", 3, "Entered early"),
    (47, "CRSB", "buy", 200, "Value", "Trading below its 5-year average price/book with improving margins. Sized small, plan to add on a base.", "value,financials", 3, None),
    (33, "HLCN", "sell", 40, None, "Hit the planned target near the prior resistance zone.", "target", 4, None),
    (28, "BLWK", "buy", 60, "Trend", "Higher highs and higher lows for three months; bought a dip into the rising 20-day average.", "trend,industrials", 4, None),
    (19, "KYTE", "buy", 400, "Mean reversion", "Oversold after a sharp drop; small position for a bounce back to the 20-day average.", "reversion,media", 2, "Ignored the earnings date"),
    (12, "KYTE", "sell", 400, None, "Stopped out after the bounce failed. Loss kept inside the plan.", "stop", 2, "Ignored the earnings date"),
    (9, "ZELV", "buy", 150, "Event", "Holding a small position into a scheduled data release. Position size set so a gap against it is acceptable.", "event,biotech", 3, None),
    (5, "CRSB", "sell", 100, None, "Took half off after a two-week rally; moved the stop to break-even on the rest.", "scale-out", 4, None),
    (2, "WSTR", "buy", 250, "Income", "Stable cash flows and a steady range; accumulating slowly inside the range.", "income,reit", 3, None),
]


def seed_paper(s) -> None:
    db, today = s.db, date.today()
    start_cash = float(s.cfg.get("paper.starting_cash", 100_000))
    state: dict[str, dict] = {}
    cash, realized, comms = start_cash, 0.0, 0.0
    order_id = 0
    for days, sym, side, qty, setup, why, tags, rating, mistake in TRADES:
        d = today - timedelta(days=days)
        while d.weekday() > 4:
            d -= timedelta(days=1)
        price = round(_close_on(s, sym, d), 2)
        comm = s.costs.commission(qty, price)
        ts = iso(datetime.combine(d, time(14, 41), tzinfo=timezone.utc))
        order_id += 1
        db.execute("INSERT INTO orders(id, account, symbol, side, qty, order_type, tif, status, filled_qty, avg_fill_price,"
                   " triggered, created_at, updated_at, note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                   (order_id, "paper", sym, side, qty, "market", "day", "filled", qty, price, 0, ts, ts, why[:120]))
        db.execute("INSERT INTO fills(order_id, account, symbol, side, qty, price, commission, slippage_cost, ts)"
                   " VALUES(?,?,?,?,?,?,?,?,?)", (order_id, "paper", sym, side, qty, price, comm, 0.0, ts))
        pos = state.setdefault(sym, {"qty": 0.0, "avg": 0.0, "real": 0.0, "opened": ts})
        if side == "buy":
            new = pos["qty"] + qty
            pos["avg"] = (pos["qty"] * pos["avg"] + qty * price + comm) / new
            if pos["qty"] == 0:
                pos["opened"] = ts
            pos["qty"] = new
            cash -= qty * price + comm
        else:
            r_ = (price - pos["avg"]) * qty - comm
            pos["qty"] -= qty
            pos["real"] += r_
            realized += r_
            cash += qty * price - comm
        comms += comm
        db.execute("INSERT INTO journal(account, order_id, symbol, ts, setup, why, mistakes, tags, rating)"
                   " VALUES(?,?,?,?,?,?,?,?,?)", ("paper", order_id, sym, ts, setup, why, mistake, tags, rating))
    for sym, p in state.items():
        db.execute("INSERT OR REPLACE INTO positions(account, symbol, qty, avg_cost, realized_pnl, opened_at) VALUES(?,?,?,?,?,?)",
                   ("paper", sym, p["qty"], p["avg"], p["real"], p["opened"]))
    db.execute("UPDATE accounts SET starting_cash=?, cash=?, realized_pnl=?, commissions=? WHERE name='paper'",
               (start_cash, cash, realized, comms))
    # daily equity curve, replayed from the trade list
    first = today - timedelta(days=TRADES[0][0])
    days_ = pd.bdate_range(first, today - timedelta(days=1))
    book: dict[str, float] = {}
    cash2 = start_cash
    trades_by_day: dict[date, list] = {}
    for days, sym, side, qty, *_ in TRADES:
        d = today - timedelta(days=days)
        while d.weekday() > 4:
            d -= timedelta(days=1)
        trades_by_day.setdefault(d, []).append((sym, side, qty))
    rows = []
    for day in days_:
        d = day.date()
        for sym, side, qty in trades_by_day.get(d, []):
            px = round(_close_on(s, sym, d), 2)
            c = s.costs.commission(qty, px)
            book[sym] = book.get(sym, 0.0) + (qty if side == "buy" else -qty)
            cash2 += (-1 if side == "buy" else 1) * qty * px - c
        mv = sum(q * _close_on(s, sym, d) for sym, q in book.items() if q > 0)
        rows.append(("paper", iso(datetime.combine(d, time(21, 0), tzinfo=timezone.utc)), cash2, mv, cash2 + mv))
    db.executemany("INSERT OR REPLACE INTO balance_history(account, ts, cash, market_value, equity) VALUES(?,?,?,?,?)", rows)


def seed_all(s) -> dict:
    out = {"insider_tx": seed_insiders(s)}
    out["news"] = seed_news(s)
    out["congress"] = seed_congress(s)
    seed_screener(s)
    seed_paper(s)
    s.db.kv_set("demo_seeded", True)
    return out
