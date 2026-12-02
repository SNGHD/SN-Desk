"""Macro & fixed income: FRED, US Treasury yield curve, ICE BofA credit spreads."""
from __future__ import annotations

import io
import re
from datetime import date, timedelta

import pandas as pd

from ..config import Config
from ..netio import Http, SourceError

FRED_API = "https://api.stlouisfed.org/fred"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv"
TREASURY_CSV = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
                "daily-treasury-rates.csv/{year}/all")

CREDIT_SPREADS = {
    "BAMLC0A1CAAA": "AAA", "BAMLC0A2CAA": "AA", "BAMLC0A3CA": "A", "BAMLC0A4CBBB": "BBB",
    "BAMLH0A1HYBB": "BB", "BAMLH0A2HYB": "B", "BAMLH0A3HYC": "CCC & lower",
    "BAMLC0A0CM": "US IG (all)", "BAMLH0A0HYM2": "US HY (all)", "BAMLHE00EHYIOAS": "Euro HY",
}
TREASURY_FRED = {"DGS1MO": 1 / 12, "DGS3MO": 0.25, "DGS6MO": 0.5, "DGS1": 1, "DGS2": 2, "DGS3": 3, "DGS5": 5,
                 "DGS7": 7, "DGS10": 10, "DGS20": 20, "DGS30": 30}
MACRO_DASH = {"FEDFUNDS": "Fed funds rate", "CPIAUCSL": "CPI (index)", "PCEPILFE": "Core PCE (index)",
              "UNRATE": "Unemployment rate", "PAYEMS": "Nonfarm payrolls (k)", "GDPC1": "Real GDP ($bn)",
              "T10Y2Y": "10Y-2Y spread", "T10YIE": "10Y breakeven inflation", "DTWEXBGS": "Broad USD index",
              "VIXCLS": "VIX", "UMCSENT": "UMich sentiment", "ICSA": "Initial claims", "MORTGAGE30US": "30Y mortgage"}
KEY_RELEASES = re.compile(r"Consumer Price Index|Employment Situation|Gross Domestic Product|Personal Income|"
                          r"Producer Price|Retail|Industrial Production|Job Openings|Housing Starts|"
                          r"Surveys of Consumers|Durable|Unemployment Insurance|FOMC|New Residential Sales|"
                          r"Existing Home|Trade|Productivity", re.I)


def tenor_years(label: str) -> float | None:
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mo|month|yr|year)", label.strip().lower())
    if not m:
        return None
    n = float(m.group(1))
    return n / 12 if m.group(2).startswith("mo") else n


def parse_treasury_csv(text: str) -> pd.DataFrame:
    df = pd.read_csv(io.StringIO(text))
    date_col = df.columns[0]
    df[date_col] = pd.to_datetime(df[date_col], errors="coerce")
    df = df.dropna(subset=[date_col]).set_index(date_col).sort_index()
    cols = {c: tenor_years(c) for c in df.columns}
    df = df[[c for c, y in cols.items() if y is not None]]
    df.columns = [cols[c] for c in df.columns]
    return df.apply(pd.to_numeric, errors="coerce").sort_index(axis=1)


class Fred:
    def __init__(self, http: Http, cfg: Config):
        self.http = http
        self.cfg = cfg

    def series(self, series_id: str, start: str | date | None = None) -> pd.Series:
        start = str(start or (date.today() - timedelta(days=3 * 365)))
        key = self.cfg.key("fred")
        if key:
            js = self.http.get(f"{FRED_API}/series/observations", feed="fred", ttl=3600,
                               params={"series_id": series_id, "api_key": key, "file_type": "json",
                                       "observation_start": start})
            obs = js.get("observations", [])
            s = pd.Series({pd.Timestamp(o["date"]): pd.to_numeric(o["value"], errors="coerce") for o in obs},
                          dtype=float)
        else:  # keyless public CSV
            txt = self.http.get(FRED_CSV, feed="fred", as_="text", ttl=3600, params={"id": series_id, "cosd": start})
            df = pd.read_csv(io.StringIO(txt))
            s = pd.Series(pd.to_numeric(df.iloc[:, 1], errors="coerce").values,
                          index=pd.to_datetime(df.iloc[:, 0]), dtype=float)
        s.name = series_id
        return s.dropna().sort_index()

    def many(self, ids: dict[str, str] | list[str], start=None) -> pd.DataFrame:
        cols = {}
        for sid in ids:
            try:
                cols[ids[sid] if isinstance(ids, dict) else sid] = self.series(sid, start)
            except SourceError:
                continue
        return pd.DataFrame(cols)

    def release_calendar(self, days: int = 14) -> list[dict]:
        key = self.cfg.key("fred")
        if not key:
            raise SourceError("fred: the release calendar needs a free FRED API key ([keys] fred)")
        today = date.today()
        js = self.http.get(f"{FRED_API}/releases/dates", feed="fred", ttl=6 * 3600, params={
            "api_key": key, "file_type": "json", "realtime_start": today.isoformat(),
            "realtime_end": (today + timedelta(days=days)).isoformat(), "include_release_dates_with_no_data": "true",
            "sort_order": "asc", "limit": 1000})
        out = []
        for r in js.get("release_dates", []):
            name = r.get("release_name", "")
            out.append({"date": r.get("date"), "release": name, "country": "US",
                        "key_release": bool(KEY_RELEASES.search(name))})
        out.sort(key=lambda r: (r["date"], not r["key_release"]))
        return out


def yield_curve_history(http: Http, fred: Fred, years_back: int = 1) -> pd.DataFrame:
    """Daily par yield curve (columns = tenor in years)."""
    frames = []
    for y in range(date.today().year - years_back, date.today().year + 1):
        try:
            txt = http.get(TREASURY_CSV.format(year=y), feed="treasury", as_="text",
                           ttl=3600 if y == date.today().year else 30 * 86400,
                           params={"type": "daily_treasury_yield_curve", "field_tdr_date_value": y,
                                   "page": "", "_format": "csv"})
            frames.append(parse_treasury_csv(txt))
        except SourceError:
            continue
    if frames:
        return pd.concat(frames).sort_index()
    df = fred.many(list(TREASURY_FRED), start=date.today() - timedelta(days=365 * years_back + 10))
    if df.empty:
        raise SourceError("treasury: neither home.treasury.gov nor FRED is reachable")
    df.columns = [TREASURY_FRED[c] for c in df.columns]
    return df.sort_index(axis=1).dropna(how="all")


def curve_snapshots(hist: pd.DataFrame) -> pd.DataFrame:
    """Today vs 1 week, 1 month, 6 months and 1 year ago."""
    hist = hist.dropna(how="all")
    last = hist.index[-1]
    rows = {}
    for label, delta in (("Today", None), ("1W ago", 7), ("1M ago", 30), ("6M ago", 182), ("1Y ago", 365)):
        if delta is None:
            rows[f"{label} ({last.date()})"] = hist.iloc[-1]
            continue
        sub = hist[hist.index <= last - pd.Timedelta(days=delta)]
        if not sub.empty:
            rows[f"{label} ({sub.index[-1].date()})"] = sub.iloc[-1]
    return pd.DataFrame(rows)


def curve_spreads(hist: pd.DataFrame) -> pd.DataFrame:
    def col(y):
        c = [x for x in hist.columns if abs(x - y) < 1e-6]
        return hist[c[0]] if c else None
    out = {}
    t3m, t2, t10, t30 = col(0.25), col(2), col(10), col(30)
    if t2 is not None and t10 is not None:
        out["2s10s"] = (t10 - t2) * 100
    if t3m is not None and t10 is not None:
        out["3m10y"] = (t10 - t3m) * 100
    if t10 is not None and t30 is not None:
        out["10s30s"] = (t30 - t10) * 100
    return pd.DataFrame(out).dropna(how="all")


def label_tenor(y: float) -> str:
    return f"{round(y * 12)}M" if y < 1 else f"{int(y)}Y" if float(y).is_integer() else f"{y}Y"
