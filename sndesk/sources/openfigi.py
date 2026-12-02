"""OpenFIGI (official, free; key optional): CUSIP -> ticker mapping and bond search."""
from __future__ import annotations

import re
from datetime import date

import pandas as pd

from ..config import Config
from ..db import Database
from ..netio import Http

API = "https://api.openfigi.com/v3"
BOND_RE = re.compile(r"(?P<coupon>\d+(?:\.\d+)?|FRN|0)\s+(?P<mat>\d{2}/\d{2}/\d{2,4})")


class OpenFigi:
    def __init__(self, http: Http, cfg: Config, db: Database):
        self.http = http
        self.cfg = cfg
        self.db = db

    @property
    def headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.cfg.key("openfigi"):
            h["X-OPENFIGI-APIKEY"] = self.cfg.key("openfigi")
        return h

    def map_cusips(self, cusips: list[str]) -> dict[str, str | None]:
        cusips = [c.upper() for c in cusips if c]
        known = {r["cusip"]: r["ticker"] for r in self.db.query(
            f"SELECT cusip, ticker FROM cusip_map WHERE cusip IN ({','.join('?' * len(cusips))})", cusips)} if cusips else {}
        todo = [c for c in cusips if c not in known]
        batch = 100 if self.cfg.key("openfigi") else 10
        for i in range(0, len(todo), batch):
            chunk = todo[i:i + batch]
            body = [{"idType": "ID_CUSIP", "idValue": c, "exchCode": "US"} for c in chunk]
            try:
                res = self.http.post(f"{API}/mapping", feed="openfigi", json_body=body, headers=self.headers,
                                     ttl=30 * 86400)
            except Exception:
                break
            for c, r in zip(chunk, res):
                data = (r or {}).get("data") or []
                t = data[0].get("ticker") if data else None
                name = data[0].get("name") if data else None
                figi = data[0].get("figi") if data else None
                known[c] = t
                self.db.execute("INSERT OR REPLACE INTO cusip_map(cusip, ticker, name, figi) VALUES(?,?,?,?)",
                                (c, t, name, figi))
        return known

    def search_bonds(self, query: str, max_pages: int = 3) -> pd.DataFrame:
        rows, start = [], None
        for _ in range(max_pages):
            body = {"query": query, "securityType2": "Corp", "marketSecDes": "Corp"}
            if start:
                body["start"] = start
            res = self.http.post(f"{API}/search", feed="openfigi", json_body=body, headers=self.headers, ttl=86400)
            rows += res.get("data") or []
            start = res.get("next")
            if not start:
                break
        out = []
        for r in rows:
            tkr = r.get("ticker") or ""
            m = BOND_RE.search(tkr)
            coupon, maturity = None, None
            if m:
                coupon = None if m.group("coupon") == "FRN" else float(m.group("coupon"))
                mm, dd, yy = m.group("mat").split("/")
                yy = int(yy) + (2000 if len(yy) == 2 and int(yy) < 70 else 1900 if len(yy) == 2 else 0)
                try:
                    maturity = date(yy, int(mm), int(dd)).isoformat()
                except ValueError:
                    maturity = None
            out.append({"figi": r.get("figi"), "ticker": tkr, "name": r.get("name"), "coupon": coupon,
                        "maturity": maturity, "type": r.get("securityType"), "exch": r.get("exchCode")})
        df = pd.DataFrame(out).drop_duplicates(subset=["ticker"]) if out else pd.DataFrame()
        return df


def screen_bonds(df: pd.DataFrame, min_coupon: float | None = None, max_coupon: float | None = None,
                 min_years: float | None = None, max_years: float | None = None) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    mat = pd.to_datetime(df["maturity"], errors="coerce")
    df["years_to_maturity"] = (mat - pd.Timestamp(date.today())).dt.days / 365.25
    df = df[df["years_to_maturity"].isna() | (df["years_to_maturity"] > 0)]
    if min_coupon is not None:
        df = df[df["coupon"] >= min_coupon]
    if max_coupon is not None:
        df = df[df["coupon"] <= max_coupon]
    if min_years is not None:
        df = df[df["years_to_maturity"] >= min_years]
    if max_years is not None:
        df = df[df["years_to_maturity"] <= max_years]
    return df.sort_values("maturity")
