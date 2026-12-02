"""Macro & fixed income panels: yield curve, credit spreads, ratings, bonds, FRED dashboard, Norway, international."""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

from .. import view as v
from ..plugins import action, panel
from ..sources import international as intl
from ..sources import macro as mac
from ..sources.openfigi import screen_bonds
from ._common import attempt

RATING_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
                "CCC+", "CCC", "CCC-", "CC", "C", "D"]


@panel("curve", "Yield Curve", commands=["CURVE", "GC", "YCRV", "IYC"], refresh=3600, size="l", category="Macro",
       help="US Treasury par curve today vs 1W/1M/6M/1Y ago, curve spreads")
def curve(ctx):
    hist, err = attempt(lambda: mac.yield_curve_history(ctx.s.http, ctx.s.fred, 1), "yield curve", pd.DataFrame())
    if err or hist is None or hist.empty:
        return v.view("US Treasury Yield Curve", err or v.error("No curve data."))
    snaps = mac.curve_snapshots(hist)
    # chart: x = tenor label, one series per snapshot (category axis)
    labels = [mac.label_tenor(y) for y in snaps.index]
    series = {col: pd.Series(snaps[col].values, index=labels) for col in snaps.columns}
    spreads = mac.curve_spreads(hist)
    tbl = snaps.copy()
    tbl.index = labels
    tbl = tbl.reset_index().rename(columns={"index": "tenor"})
    today_col = snaps.columns[0]
    for c in snaps.columns[1:]:
        tbl[f"Δ vs {c.split(' (')[0]} (bp)"] = (snaps[today_col].values - snaps[c].values) * 100
    return v.view("US Treasury Yield Curve",
                  {"type": "chart", "kind": "category", "series": [{"name": k, "data": [[i, float(x) if x == x else None]
                                                                                    for i, x in s.items()]}
                                                                   for k, s in series.items()],
                   "y_fmt": "num", "height": 260, "title": "Par yield (%)"},
                  v.table(tbl, [("tenor", "Tenor", "text")] + [(c, c, "num") for c in tbl.columns if c != "tenor"]),
                  v.line_chart(spreads, title="Curve spreads (bp)", zero_line=True) if not spreads.empty else None,
                  source="home.treasury.gov (fallback FRED)", asof=hist.index[-1])


@panel("credit", "Credit Spreads", commands=["CREDIT", "SPREADS", "CDS", "OAS"], refresh=3600, size="l",
       category="Macro", help="ICE BofA option-adjusted spreads by rating bucket (FRED)")
def credit(ctx):
    start = date.today() - timedelta(days=int(ctx.param("days", 3 * 365)))
    df, err = attempt(lambda: ctx.s.fred.many(mac.CREDIT_SPREADS, start=start), "FRED credit spreads", pd.DataFrame())
    if err or df is None or df.empty:
        return v.view("Credit Spreads", err or v.error("No data."))
    df = df.ffill()
    last = df.iloc[-1]
    rows = []
    for c in df.columns:
        s = df[c].dropna()
        if s.empty:
            continue
        def ago(days):
            sub = s[s.index <= s.index[-1] - pd.Timedelta(days=days)]
            return float(s.iloc[-1] - sub.iloc[-1]) * 100 if len(sub) else None
        rows.append({"bucket": c, "oas_bp": float(last[c]) * 100, "chg_1w_bp": ago(7), "chg_1m_bp": ago(30),
                     "chg_1y_bp": ago(365), "pctile_3y": float((s <= s.iloc[-1]).mean()), "min_3y_bp": float(s.min()) * 100,
                     "max_3y_bp": float(s.max()) * 100})
    rating_cols = [c for c in ["AAA", "AA", "A", "BBB", "BB", "B", "CCC & lower"] if c in df.columns]
    return v.view("Credit Spreads (ICE BofA OAS)",
                  v.table(rows, [("bucket", "Bucket", "text"), ("oas_bp", "OAS (bp)", "num"), ("chg_1w_bp", "1W Δ", "num"),
                                 ("chg_1m_bp", "1M Δ", "num"), ("chg_1y_bp", "1Y Δ", "num"),
                                 ("pctile_3y", "3Y percentile", "pct"), ("min_3y_bp", "3Y min", "num"),
                                 ("max_3y_bp", "3Y max", "num")]),
                  v.line_chart(df[[c for c in rating_cols if c in ("AAA", "A", "BBB")]] * 100, title="Investment grade (bp)"),
                  v.line_chart(df[[c for c in rating_cols if c in ("BB", "B", "CCC & lower")]] * 100, title="High yield (bp)"),
                  source="FRED (ICE BofA indices)", asof=df.index[-1])


@panel("ratings", "Credit Ratings", commands=["RATINGS", "CRPR", "RATING"], size="m", category="Macro",
       help="Moody's/S&P-style ratings: manual entry, plus index-level spreads by bucket")
def ratings(ctx):
    rows = ctx.s.db.query("SELECT * FROM credit_ratings ORDER BY issuer, date DESC")
    for r in rows:
        r["_actions"] = [{"label": "Delete", "action": "rating_delete", "payload": {"id": r["id"]}}]
    return v.view("Credit Ratings",
                  v.form("rating_add", [
                      {"name": "issuer", "label": "Issuer", "type": "text"},
                      {"name": "ticker", "label": "Ticker", "type": "text", "value": ctx.ticker or ""},
                      {"name": "agency", "label": "Agency", "type": "select", "options": ["S&P", "Moody's", "Fitch", "Scope", "Other"]},
                      {"name": "rating", "label": "Rating", "type": "select", "options": RATING_SCALE + ["Aaa", "Aa1", "Aa2", "Aa3",
                                                                                                          "A1", "A2", "A3", "Baa1",
                                                                                                          "Baa2", "Baa3", "Ba1", "Ba2",
                                                                                                          "Ba3", "B1", "B2", "B3", "Caa1"]},
                      {"name": "outlook", "label": "Outlook", "type": "select", "options": ["Stable", "Positive", "Negative", "Watch"]},
                      {"name": "date", "label": "Date", "type": "date", "value": date.today().isoformat()},
                      {"name": "note", "label": "Note", "type": "text"}], submit="Save rating", inline=True),
                  v.table(rows, [("issuer", "Issuer", "text"), ("ticker", "Ticker", "ticker"), ("agency", "Agency", "text"),
                                 ("rating", "Rating", "text"), ("outlook", "Outlook", "text"), ("date", "Date", "date"),
                                 ("note", "Note", "text")], empty="No ratings entered yet."),
                  v.buttons([{"label": "Spreads by rating bucket", "command": "CREDIT"}]),
                  v.text("Agency ratings are licensed data; enter them manually from public press releases.", cls="muted"))


@action("rating_add")
def act_rating_add(s, p):
    if not p.get("issuer"):
        raise ValueError("issuer is required")
    s.db.execute("INSERT INTO credit_ratings(issuer, ticker, agency, rating, outlook, date, note) VALUES(?,?,?,?,?,?,?)",
                 (p["issuer"], (p.get("ticker") or "").upper() or None, p.get("agency"), p.get("rating"),
                  p.get("outlook"), p.get("date"), p.get("note")))
    return {"message": "Rating saved", "refresh": ["ratings"]}


@action("rating_delete")
def act_rating_delete(s, p):
    s.db.execute("DELETE FROM credit_ratings WHERE id=?", (int(p["id"]),))
    return {"message": "Rating deleted", "refresh": ["ratings"]}


@panel("bonds", "Bond Screener", commands=["BONDS", "SRCH", "DEBT"], size="l", category="Macro",
       help="Corporate bonds by issuer via OpenFIGI; filter coupon and maturity", args_help="BONDS APPLE")
def bonds(ctx):
    q = ctx.param("q") or " ".join(ctx.args) or (ctx.ticker or "")
    form = v.form("set_params", [{"name": "q", "label": "Issuer", "type": "text", "value": q},
                                 {"name": "min_coupon", "label": "Min cpn", "type": "number", "value": ctx.param("min_coupon", "")},
                                 {"name": "max_years", "label": "Max years", "type": "number", "value": ctx.param("max_years", "")},
                                 {"name": "min_years", "label": "Min years", "type": "number", "value": ctx.param("min_years", "")}],
                  submit="Search", inline=True)
    if not q:
        return v.view("Bond Screener", form, v.notice("Enter an issuer name or ticker, e.g. APPLE or AAPL."))
    df, err = attempt(lambda: ctx.s.figi.search_bonds(q), "OpenFIGI", pd.DataFrame())
    f = lambda k: float(ctx.param(k)) if ctx.param(k) else None  # noqa: E731
    df = screen_bonds(df, f("min_coupon"), None, f("min_years"), f("max_years")) if df is not None else df
    return v.view(f"Bonds: {q}", form, err,
                  v.table(df, [("ticker", "Bond", "text"), ("name", "Issuer", "text"), ("coupon", "Coupon", "num"),
                               ("maturity", "Maturity", "date"), ("years_to_maturity", "Years", "num"),
                               ("type", "Type", "text"), ("figi", "FIGI", "text")], empty="No bonds found."),
                  v.text("OpenFIGI gives identifiers, coupon and maturity - not prices or yields.", cls="muted"),
                  source="OpenFIGI")


@panel("macro", "Macro Dashboard", commands=["MACRO", "ECST", "FRED"], refresh=3600, size="xl", category="Macro",
       help="Key US macro series from FRED", args_help="FRED <SERIES_ID> to chart any series")
def macro_dash(ctx):
    sid = (ctx.arg(0) or ctx.param("series") or "").upper()
    if sid:
        s_, err = attempt(lambda: ctx.s.fred.series(sid, start=date.today() - timedelta(days=3650)), f"FRED {sid}")
        return v.view(f"FRED {sid}", err, v.line_chart({sid: s_}, height=300) if s_ is not None else None, source="FRED")
    df, err = attempt(lambda: ctx.s.fred.many(mac.MACRO_DASH, start=date.today() - timedelta(days=5 * 365)), "FRED",
                      pd.DataFrame())
    if err or df is None or df.empty:
        return v.view("Macro Dashboard", err or v.error("No data."))
    rows = []
    for c in df.columns:
        s_ = df[c].dropna()
        if s_.empty:
            continue
        yoy = None
        prev = s_[s_.index <= s_.index[-1] - pd.Timedelta(days=365)]
        if len(prev):
            yoy = s_.iloc[-1] / prev.iloc[-1] - 1 if "index" in c.lower() or c.startswith(("Nonfarm", "Real GDP")) else None
        rows.append({"series": c, "last": float(s_.iloc[-1]), "date": s_.index[-1].date().isoformat(),
                     "prior": float(s_.iloc[-2]) if len(s_) > 1 else None, "yoy": yoy})
    infl = {}
    for c in ("CPI (index)", "Core PCE (index)"):
        if c in df:
            s_ = df[c].dropna()
            infl[c.replace(" (index)", " YoY")] = s_.pct_change(12 if len(s_) > 100 else 4).dropna()
    return v.view("US Macro Dashboard",
                  v.table(rows, [("series", "Series", "text"), ("last", "Last", "num"), ("prior", "Prior", "num"),
                                 ("yoy", "YoY", "chg"), ("date", "As of", "date")]),
                  v.row(v.line_chart(infl, title="Inflation YoY", y_fmt="pct") if infl else None,
                        v.line_chart({k: df[k].dropna() for k in ("Fed funds rate", "Unemployment rate") if k in df},
                                     title="Fed funds vs unemployment (%)")),
                  v.text("Chart any series: FRED <ID> (e.g. FRED DGS10).", cls="muted"), source="FRED")


@panel("norway", "Norway", commands=["NORWAY", "NO", "NOK", "OSLO"], refresh=3600, size="xl", category="Macro",
       help="Norges Bank policy rate & NOK FX, SSB CPI, Oslo Børs NewsWeb")
def norway(ctx):
    fx, e1 = attempt(lambda: intl.norges_bank_fx(ctx.s.http), "Norges Bank FX", pd.DataFrame())
    rate, e2 = attempt(lambda: intl.norges_bank_policy_rate(ctx.s.http), "Norges Bank policy rate")
    cpi, e3 = attempt(lambda: intl.ssb_cpi(ctx.s.http), "SSB CPI")
    nw, e4 = attempt(lambda: intl.newsweb(ctx.s.http, ctx.param("issuer")), "Oslo Børs NewsWeb", pd.DataFrame())
    kv = []
    if rate is not None and len(rate):
        kv.append(("Policy rate", f"{rate.iloc[-1]:.2f}%  ({rate.index[-1].date()})"))
    if cpi is not None and len(cpi):
        kv.append(("CPI 12m", f"{cpi.iloc[-1]:.1f}%  ({cpi.index[-1]:%Y-%m})"))
    if fx is not None and not fx.empty:
        for c in fx.columns:
            kv.append((f"{c}/NOK", float(fx[c].dropna().iloc[-1])))
    return v.view("Norway", e1, e2, e3, v.kv(kv, cols=3) if kv else None,
                  v.row(v.line_chart(fx, title="NOK exchange rates (Norges Bank)") if fx is not None and not fx.empty else None,
                        v.line_chart({"Policy rate": rate, "CPI 12m": cpi} if cpi is not None else {"Policy rate": rate},
                                     title="Policy rate vs CPI (%)") if rate is not None and len(rate) else None),
                  v.form("set_params", [{"name": "issuer", "label": "NewsWeb issuer", "type": "text",
                                         "value": ctx.param("issuer", ""), "placeholder": "EQNR"}], submit="Filter",
                         inline=True),
                  e4 or v.table(nw, [("ts", "Time", "datetime"), ("issuer", "Issuer", "text"), ("title", "Title", "text"),
                                     ("category", "Category", "text"), ("url", "Link", "link")], title="Oslo Børs NewsWeb"),
                  source="Norges Bank, SSB, Oslo Børs")


@panel("international", "International Macro", commands=["INTL", "WORLD", "ECB", "IMF", "OECD"], refresh=86400,
       size="xl", category="Macro", help="ECB rates/FX, IMF growth forecasts, World Bank, OECD leading indicators")
def international(ctx):
    dfr, e1 = attempt(lambda: intl.ecb_series(ctx.s.http, "FM", "B.U2.EUR.4F.KR.DFR.LEV"), "ECB deposit rate")
    eurusd, e2 = attempt(lambda: intl.ecb_series(ctx.s.http, "EXR", "D.USD.EUR.SP00.A"), "ECB EUR/USD")
    imf, e3 = attempt(lambda: intl.imf_weo(ctx.s.http), "IMF WEO", pd.DataFrame())
    wb, e4 = attempt(lambda: intl.world_bank(ctx.s.http, "FP.CPI.TOTL.ZG"), "World Bank inflation", pd.DataFrame())
    cli, e5 = attempt(lambda: intl.oecd_cli(ctx.s.http), "OECD CLI", pd.DataFrame())
    blocks = [e1, e2, e3, e4, e5]
    blocks.append(v.row(v.line_chart({"ECB deposit rate": dfr}, title="ECB deposit facility (%)") if dfr is not None else None,
                        v.line_chart({"EUR/USD": eurusd}, title="EUR/USD (ECB reference)") if eurusd is not None else None))
    if imf is not None and not imf.empty:
        t = imf.T.reset_index().rename(columns={"index": "country"})
        t.columns = [str(c) for c in t.columns]
        blocks.append(v.table(t, [("country", "Country", "text")] + [(c, c, "num") for c in t.columns if c != "country"],
                              title="IMF real GDP growth (%), incl. forecasts"))
    if wb is not None and not wb.empty:
        blocks.append(v.line_chart(wb, title="Inflation, consumer prices (%) - World Bank"))
    if cli is not None and not cli.empty:
        blocks.append(v.line_chart(cli, title="OECD composite leading indicators (100 = trend)"))
    return v.view("International Macro", *blocks, source="ECB, IMF, World Bank, OECD")
