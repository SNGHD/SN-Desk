"""Offline stand-ins for the SEC, FRED and OpenFIGI clients. They answer from the invented universe."""
from __future__ import annotations

import zlib
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd

from ..sources.sec import ITEMS_8K, Edgar
from ..util import utcnow
from . import universe as U


def _rng(*parts) -> np.random.RandomState:
    return np.random.RandomState(zlib.crc32("|".join(map(str, parts)).encode()) & 0x7FFFFFFF)


def _cik(ticker: str) -> str:
    return str(9_000_000_000 + zlib.crc32(ticker.encode()) % 900_000_000)


class DemoEdgar(Edgar):
    """SEC client with no network. Form 4 rows are seeded into the database (see seed.py)."""

    def ticker_map(self) -> dict[str, dict]:
        return {c.ticker: {"cik": _cik(c.ticker), "title": c.name} for c in U.COMPANIES}

    def cik(self, ticker: str) -> str:
        if ticker.upper() not in U.BY_TICKER:
            raise ValueError(f"{ticker} is not in the demo universe")
        return _cik(ticker.upper())

    def ticker_for_cik(self, cik):
        return next((c.ticker for c in U.COMPANIES if _cik(c.ticker) == str(cik)), None)

    def search(self, query: str, limit: int = 15) -> list[dict]:
        q = query.upper()
        return [{"ticker": c.ticker, "title": c.name} for c in U.COMPANIES
                if c.ticker.startswith(q) or q in c.name.upper()][:limit]

    # insider rows come from the seeded table
    def form4_for_ticker(self, ticker: str, limit: int = 40) -> int:
        return 0

    def ingest_current_form4(self, count: int = 100) -> int:
        return 0

    def recent_filings(self, ticker=None, forms=None, limit=50, cik=None) -> list[dict]:
        co = U.BY_TICKER.get((ticker or "").upper())
        if co is None:
            return []
        r = _rng(co.ticker, "filings")
        rows = []
        day = date.today() - timedelta(days=int(r.randint(2, 9)))
        plan = ["8-K", "8-K", "10-Q", "8-K", "DEF 14A", "8-K", "10-K", "8-K", "8-K", "10-Q", "8-K", "S-8", "8-K", "10-Q"]
        items = ["2.02", "5.02", "", "7.01", "", "8.01", "", "1.01", "2.02", "", "5.07", "", "7.01", "2.02"]
        for i, (form, item) in enumerate(zip(plan, items)):
            day -= timedelta(days=int(r.randint(9, 38)))
            if forms and form not in forms:
                continue
            acc = f"DEMO-{co.ticker}-{i:04d}"
            rows.append({"accession": acc, "form": form, "filed": day.isoformat(),
                         "accepted": f"{day.isoformat()}T21:{int(r.randint(0, 59)):02d}:00.000Z", "report_date": day.isoformat(),
                         "items": item, "primary_doc": "", "description": f"{form} (invented)", "url": "", "folder": "",
                         "index_url": "", "cik": _cik(co.ticker), "company": co.name})
        return rows[:limit]

    def events_8k(self, ticker: str, limit: int = 25) -> list[dict]:
        out = []
        for f in self.recent_filings(ticker, {"8-K", "8-K/A"}, limit=limit):
            codes = [c.strip() for c in (f["items"] or "").split(",") if c.strip()]
            f["item_text"] = "; ".join(ITEMS_8K.get(c, c) for c in codes)
            out.append(f)
        return out

    def activist_filings(self, ticker: str, limit: int = 20) -> list[dict]:
        co = U.BY_TICKER.get(ticker.upper())
        if co is None or zlib.crc32(co.ticker.encode()) % 3:
            return []
        d = date.today() - timedelta(days=41)
        return [{"accession": f"DEMO-13G-{co.ticker}", "form": "SC 13G/A", "filed": d.isoformat(), "kind": "Passive (13G)",
                 "filer": U.FUNDS["OAKMERE"][0], "url": ""}]

    def current_activist(self, count: int = 40) -> list[dict]:
        now = utcnow()
        rows = []
        for i, (co, fund, form) in enumerate([(U.BY_TICKER["LMNR"], "HARBORLIGHT", "SC 13D"), (U.BY_TICKER["TRFX"], "REDWILLOW", "SC 13D/A"),
                                              (U.BY_TICKER["WSTR"], "SILVERPINE", "SC 13G"), (U.BY_TICKER["ORBQ"], "GREYSTONE", "SC 13G/A")]):
            rows.append({"accession": f"DEMO-ACT-{i}", "form": form, "updated": (now - timedelta(hours=3 + 7 * i)).isoformat(),
                         "link": "", "subject_name": co.name, "filed_by_name": U.FUNDS[fund][0]})
        return rows

    def thirteen_f(self, cik: str, periods: int = 2) -> list[dict]:
        fund = next((v for v in U.FUNDS.values() if v[1].lstrip("0") == str(cik).lstrip("0")), None)
        if fund is None:
            return []
        today = date.today()
        q_end = date(today.year, ((today.month - 1) // 3) * 3 + 1, 1) - timedelta(days=1)
        out = []
        for k in range(periods):
            end = (pd.Timestamp(q_end) - pd.offsets.QuarterEnd(k)).date() if k else q_end
            r_cur = _rng(fund[1], end.isoformat())
            rows = []
            for co in U.COMPANIES:
                base = _rng(fund[1], co.ticker)
                if base.rand() < 0.35:
                    continue
                shares0 = float(base.uniform(0.4, 9.0) * 1e6)
                drift = 1.0 + (float(r_cur.uniform(-0.35, 0.45)) if k == 0 else 0.0)
                shares = round(shares0 * drift)
                if k == 0 and r_cur.rand() < 0.08:
                    shares = 0 if base.rand() < 0.5 else shares
                px = float(co.price * (0.92 + 0.1 * k))
                if shares:
                    rows.append({"cusip": f"DEMO{co.ticker}00".upper()[:9], "put_call": "", "issuer": co.name.upper(),
                                 "title_class": "COM", "value": shares * px, "shares": float(shares)})
            df = pd.DataFrame(rows)
            filed = end + timedelta(days=44)
            out.append({"period": end.isoformat(), "accession": f"DEMO-13F-{fund[1]}-{k}", "filed": filed.isoformat(),
                        "holdings": df, "filer": fund[0]})
        return out


class DemoFigi:
    """CUSIP -> ticker for the invented 13F holdings (the fake CUSIP encodes the ticker)."""

    def __init__(self, *_a, **_k):
        pass

    def map_cusips(self, cusips):
        return {c: (c[4:8] if c.startswith("DEMO") and c[4:8] in U.BY_TICKER else None) for c in cusips}

    def search_bonds(self, *_a, **_k):
        return pd.DataFrame()


# --------------------------------------------------------------------------------------------- FRED
# (level, monthly-ish wobble, trend per year) - invented numbers, not real macro data
_FRED = {
    "FEDFUNDS": (3.9, 0.06, -0.20), "CPIAUCSL": (305.0, 0.18, 9.0), "PCEPILFE": (128.0, 0.08, 3.1), "UNRATE": (4.2, 0.12, 0.1),
    "PAYEMS": (159000.0, 90.0, 1500.0), "GDPC1": (23400.0, 40.0, 450.0), "T10Y2Y": (0.35, 0.05, 0.1),
    "T10YIE": (2.25, 0.04, 0.0), "DTWEXBGS": (121.0, 0.4, -1.0), "VIXCLS": (17.0, 1.6, 0.0), "UMCSENT": (68.0, 2.0, 1.0),
    "ICSA": (225000.0, 6000.0, 0.0), "MORTGAGE30US": (6.3, 0.07, -0.2),
    "DGS1MO": (3.7, 0.04, -0.2), "DGS3MO": (3.72, 0.04, -0.2), "DGS6MO": (3.68, 0.04, -0.2), "DGS1": (3.55, 0.05, -0.2),
    "DGS2": (3.5, 0.06, -0.1), "DGS3": (3.55, 0.06, 0.0), "DGS5": (3.7, 0.06, 0.0), "DGS7": (3.9, 0.06, 0.05),
    "DGS10": (4.1, 0.06, 0.1), "DGS20": (4.55, 0.06, 0.1), "DGS30": (4.45, 0.06, 0.1),
    "BAMLC0A1CAAA": (0.45, 0.012, 0), "BAMLC0A2CAA": (0.6, 0.015, 0), "BAMLC0A3CA": (0.85, 0.02, 0),
    "BAMLC0A4CBBB": (1.2, 0.03, 0), "BAMLH0A1HYBB": (2.0, 0.06, 0), "BAMLH0A2HYB": (3.6, 0.1, 0),
    "BAMLH0A3HYC": (8.4, 0.3, 0), "BAMLC0A0CM": (0.95, 0.02, 0), "BAMLH0A0HYM2": (3.1, 0.09, 0), "BAMLHE00EHYIOAS": (3.4, 0.1, 0),
}
_TENOR = {"DGS1MO": -1.0, "DGS3MO": -0.9, "DGS6MO": -0.8, "DGS1": -0.6, "DGS2": -0.4, "DGS3": -0.2, "DGS5": 0.0,
          "DGS7": 0.2, "DGS10": 0.4, "DGS20": 0.7, "DGS30": 0.8}  # how strongly each maturity follows the shared slope
_DAILY = {"VIXCLS", "T10Y2Y", "T10YIE", "DTWEXBGS", "ICSA", "MORTGAGE30US"} | {k for k in _FRED if k.startswith(("DGS", "BAML"))}
_WEEKLY = {"ICSA", "MORTGAGE30US"}


class DemoFred:
    """FRED look-alike that returns invented random-walk series."""

    def __init__(self, *_a, **_k):
        pass

    def series(self, series_id: str, start=None) -> pd.Series:
        lvl, wob, trend = _FRED.get(series_id, (100.0, 1.0, 0.0))
        start = pd.Timestamp(start or (date.today() - timedelta(days=3 * 365)))
        end = pd.Timestamp(date.today() - timedelta(days=1))
        freq = "W-FRI" if series_id in _WEEKLY else "B" if series_id in _DAILY else "MS"
        idx = pd.date_range(start, end, freq=freq)
        if len(idx) < 2:
            idx = pd.date_range(end - pd.Timedelta(days=60), end, freq="B")
        r = _rng("fred", series_id)
        steps = r.standard_normal(len(idx)) * wob * (0.35 if freq == "B" else 1.0)
        walk = np.cumsum(steps)
        if series_id in _TENOR:
            # Treasury yields move together: one shared "level" walk and one shared "slope" walk, plus a little noise,
            # so the invented curve keeps a believable shape.
            days = pd.bdate_range(idx[0], idx[-1])
            lvl_w = np.cumsum(_rng("curve-level", len(days)).standard_normal(len(days))) * 0.035
            slope_w = np.cumsum(_rng("curve-slope", len(days)).standard_normal(len(days))) * 0.02
            pos = days.get_indexer(idx, method="nearest")
            walk = lvl_w[pos] + slope_w[pos] * _TENOR[series_id] + np.cumsum(r.standard_normal(len(idx))) * 0.004
        walk = walk - walk[-1]                               # end at the chosen level
        years = (idx - idx[-1]).days.values / 365.0
        vals = lvl + walk + trend * years
        if series_id.startswith("BAML") or series_id in ("UNRATE", "VIXCLS", "ICSA", "MORTGAGE30US"):
            vals = np.maximum(vals, lvl * 0.35)
        return pd.Series(vals, index=idx, name=series_id)

    def many(self, ids, start=None) -> pd.DataFrame:
        cols = {}
        for sid in ids:
            cols[ids[sid] if isinstance(ids, dict) else sid] = self.series(sid, start)
        return pd.DataFrame(cols)

    def release_calendar(self, days: int = 14) -> list[dict]:
        today = date.today()
        names = [("Consumer Price Index", True), ("Employment Situation", True), ("Gross Domestic Product", True),
                 ("Producer Price Index", True), ("Retail Sales", True), ("Industrial Production", True),
                 ("Job Openings and Labor Turnover", True), ("Housing Starts", True), ("Surveys of Consumers", True),
                 ("Unemployment Insurance Weekly Claims", True), ("Durable Goods Orders", True),
                 ("Advance Economic Indicators (invented)", False), ("Regional Manufacturing Survey (invented)", False)]
        r = _rng("rel", today.isoformat())
        out = []
        for i, (n, key) in enumerate(names):
            d = today + timedelta(days=1 + int((i * days / len(names)) + r.randint(0, 2)))
            out.append({"date": d.isoformat(), "release": n, "country": "US", "key_release": key})
        out.sort(key=lambda x: (x["date"], not x["key_release"]))
        return out
