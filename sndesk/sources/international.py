"""Norway & international data: Norges Bank, SSB, Oslo Børs NewsWeb, ECB, World Bank, IMF, OECD.

All official, keyless APIs. NewsWeb has no documented public API, so it is best effort.
"""
from __future__ import annotations

import io
from datetime import date, timedelta

import pandas as pd

from ..netio import Http, SourceError


def _sdmx_json_series(js: dict) -> dict[str, pd.Series]:
    """Minimal SDMX-JSON 1.0/2.0 reader (Norges Bank, ECB)."""
    data = js.get("data", js)
    structure = data.get("structure") or (data.get("structures") or [{}])[0]
    obs_dims = structure["dimensions"]["observation"]
    times = [v.get("id") or v.get("name") for v in obs_dims[0]["values"]]
    series_dims = structure["dimensions"].get("series", [])
    out = {}
    datasets = data.get("dataSets") or data.get("datasets") or []
    for key, ser in (datasets[0].get("series", {}) if datasets else {}).items():
        parts = [int(p) for p in key.split(":")]
        name = "/".join(series_dims[i]["values"][p].get("id") for i, p in enumerate(parts)) if series_dims else key
        vals = {}
        for t_idx, ob in ser.get("observations", {}).items():
            try:
                vals[pd.Timestamp(times[int(t_idx)])] = float(ob[0])
            except (TypeError, ValueError, IndexError):
                continue
        out[name] = pd.Series(vals).sort_index()
    return out


def norges_bank_fx(http: Http, currencies=("USD", "EUR", "SEK", "GBP", "DKK"), days: int = 180) -> pd.DataFrame:
    js = http.get(f"https://data.norges-bank.no/api/data/EXR/B.{'+'.join(currencies)}.NOK.SP", feed="international",
                  ttl=3600, params={"format": "sdmx-json", "startPeriod": (date.today() - timedelta(days=days)).isoformat(),
                                    "locale": "en"})
    series = _sdmx_json_series(js)
    return pd.DataFrame({k.split("/")[1] if "/" in k else k: v for k, v in series.items()})


def norges_bank_policy_rate(http: Http, days: int = 3 * 365) -> pd.Series:
    js = http.get("https://data.norges-bank.no/api/data/IR/B.KPRA.SD.", feed="international", ttl=6 * 3600,
                  params={"format": "sdmx-json", "startPeriod": (date.today() - timedelta(days=days)).isoformat(),
                          "locale": "en"})
    series = _sdmx_json_series(js)
    return next(iter(series.values())) if series else pd.Series(dtype=float)


def ecb_series(http: Http, flow: str, key: str, start: str | None = None) -> pd.Series:
    start = start or (date.today() - timedelta(days=3 * 365)).isoformat()
    txt = http.get(f"https://data-api.ecb.europa.eu/service/data/{flow}/{key}", feed="international", as_="text",
                   ttl=6 * 3600, params={"format": "csvdata", "startPeriod": start})
    df = pd.read_csv(io.StringIO(txt))
    return pd.Series(pd.to_numeric(df["OBS_VALUE"], errors="coerce").values,
                     index=pd.to_datetime(df["TIME_PERIOD"])).dropna().sort_index()


def ssb_cpi(http: Http) -> pd.Series:
    """Norway CPI, 12-month change (SSB table 03013)."""
    body = {"query": [{"code": "Konsumgrp", "selection": {"filter": "vs:CoiCop2016niva1", "values": ["TOTAL"]}},
                      {"code": "ContentsCode", "selection": {"filter": "item", "values": ["Tolvmanedersendring"]}},
                      {"code": "Tid", "selection": {"filter": "top", "values": ["36"]}}],
            "response": {"format": "json-stat2"}}
    js = http.post("https://data.ssb.no/api/v0/en/table/03013/", feed="international", json_body=body, ttl=6 * 3600)
    times = list(js["dimension"]["Tid"]["category"]["index"].keys())
    vals = js["value"]
    idx = [pd.Timestamp(t.replace("M", "-")) for t in times]
    return pd.Series(vals, index=idx, dtype=float).sort_index()


def world_bank(http: Http, indicator: str, countries=("NOR", "USA", "EUU", "CHN", "JPN", "GBR")) -> pd.DataFrame:
    js = http.get(f"https://api.worldbank.org/v2/country/{';'.join(countries)}/indicator/{indicator}",
                  feed="international", ttl=7 * 86400, params={"format": "json", "per_page": 500, "mrv": 10})
    if not isinstance(js, list) or len(js) < 2 or not js[1]:
        return pd.DataFrame()
    df = pd.DataFrame([{"country": r["country"]["value"], "year": int(r["date"]), "value": r["value"]} for r in js[1]])
    return df.pivot(index="year", columns="country", values="value").sort_index()


def imf_weo(http: Http, indicator: str = "NGDP_RPCH", countries=("NOR", "USA", "DEU", "GBR", "CHN", "JPN", "SWE")) -> pd.DataFrame:
    js = http.get(f"https://www.imf.org/external/datamapper/api/v1/{indicator}/{'/'.join(countries)}",
                  feed="international", ttl=7 * 86400)
    vals = js.get("values", {}).get(indicator, {})
    df = pd.DataFrame({c: pd.Series(v) for c, v in vals.items()})
    if df.empty:
        return df
    df.index = df.index.astype(int)
    this = date.today().year
    return df.loc[(df.index >= this - 4) & (df.index <= this + 2)].sort_index()


def oecd_cli(http: Http, countries=("NOR", "USA", "DEU", "GBR", "JPN", "CHN")) -> pd.DataFrame:
    url = (f"https://sdmx.oecd.org/public/rest/data/OECD.SDD.STES,DSD_STES@DF_CLI,4.1/"
           f"{'+'.join(countries)}.M.LI...AA...H")
    txt = http.get(url, feed="international", as_="text", ttl=7 * 86400,
                   params={"startPeriod": str(date.today().year - 3), "format": "csvfilewithlabels"})
    df = pd.read_csv(io.StringIO(txt))
    if df.empty or "TIME_PERIOD" not in df:
        return pd.DataFrame()
    df["TIME_PERIOD"] = pd.to_datetime(df["TIME_PERIOD"])
    return df.pivot_table(index="TIME_PERIOD", columns="REF_AREA", values="OBS_VALUE").sort_index()


def newsweb(http: Http, issuer: str | None = None, days: int = 7) -> pd.DataFrame:
    """Oslo Børs NewsWeb announcements (undocumented endpoint used by the NewsWeb site)."""
    to = date.today()
    params = {"category": "", "issuer": issuer or "", "fromDate": (to - timedelta(days=days)).isoformat(),
              "toDate": to.isoformat(), "market": "", "messageTitle": ""}
    try:
        js = http.post("https://api3.oslo.oslobors.no/v1/newsreader/list", feed="international:newsweb",
                       params=params, ttl=600)
    except SourceError:
        js = http.get("https://api3.oslo.oslobors.no/v1/newsreader/list", feed="international:newsweb",
                      params=params, ttl=600)
    msgs = (js.get("data") or {}).get("messages") or js.get("messages") or []
    return pd.DataFrame([{"ts": m.get("publishedTime"), "issuer": m.get("issuerSign") or m.get("issuerName"),
                          "title": m.get("title"), "category": ", ".join(c.get("category_en", "") for c in
                                                                     m.get("category", []) if isinstance(c, dict)),
                          "url": f"https://newsweb.oslobors.no/message/{m.get('messageId')}"} for m in msgs])
