"""Insider & ownership intelligence panels."""
from __future__ import annotations

import pandas as pd

from .. import view as v
from ..analytics import insiders as ins
from ..plugins import action, panel
from ..sources import shorts_options as so
from ..sources.congress import Congress
from ..sources.sec import WHALES
from ._common import attempt, background, job_status, need_ticker

INSIDER_COLS = [("tx_date", "Trade", "date"), ("filed_at", "Filed", "datetime"), ("ticker", "Ticker", "ticker"),
                ("owner_name", "Insider", "text"), ("role", "Role", "text"), ("side", "Side", "side"),
                ("shares", "Shares", "int"), ("price", "Price", "num"), ("value", "Value", "money"),
                ("owned_after", "Owned after", "int"), ("noise_reason", "Noise", "text"), ("url", "Filing", "link")]


def _filter_form(ctx, action_params: dict) -> dict:
    return v.form("set_params", [
        {"name": "side", "label": "Side", "type": "select", "options": ["", "buy", "sell"], "value": ctx.param("side", "")},
        {"name": "role", "label": "Role", "type": "select", "options": ["", "CEO", "CFO", "Officer", "Director", "10%"],
         "value": ctx.param("role", "")},
        {"name": "min_value", "label": "Min $", "type": "number", "value": ctx.param("min_value", "")},
        {"name": "days", "label": "Days", "type": "number", "value": ctx.param("days", action_params.get("days", 90))},
        {"name": "noise", "label": "Show noise", "type": "checkbox", "value": ctx.param("noise", "")},
    ], submit="Filter", inline=True)


def _sec_hint(s) -> dict | None:
    if not s.cfg.sec_user_agent_ok:
        return v.error("SEC EDGAR is not configured.",
                       'Open config.toml and set [sec] user_agent = "SN Desk yourname@example.com" (SEC requirement).')
    return None


@panel("insiders", "Insider Activity", commands=["INSIDERS", "INS", "FORM4"], needs_ticker=True, refresh=300,
       size="l", category="Insiders", help="Form 4 insider trades for a ticker, net buying and clusters")
def insiders(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    hint = _sec_hint(ctx.s)
    err = None
    if not hint:
        _, err = attempt(lambda: ctx.s.edgar.form4_for_ticker(t, limit=int(ctx.param("filings", 40))), "SEC download")
    days = int(ctx.param("days", 365))
    df = ins.load_transactions(ctx.s.db, t, days=days, side=ctx.param("side") or None,
                               min_value=float(ctx.param("min_value")) if ctx.param("min_value") else None,
                               role=ctx.param("role") or None, include_noise=bool(ctx.param("noise")))
    net = ins.net_activity(ctx.s.db, t)
    clusters = ins.cluster_buys(ctx.s.db, days=days, ticker=t)
    chart = None
    if not df.empty:
        m = df[df["code"].isin(["P", "S"])].copy()
        if not m.empty:
            m["month"] = pd.to_datetime(m["tx_date"]).dt.to_period("M").astype(str)
            m["signed"] = m.apply(lambda r: r["value"] if r["code"] == "P" else -(r["value"] or 0), axis=1)
            g = m.groupby("month")["signed"].sum().tail(18)
            chart = v.bar_chart(list(g.index), list(g.values), title="Net insider $ by month", y_fmt="money")
    cl = None
    if not clusters.empty:
        cl = v.notice("Cluster buy: " + "; ".join(f"{r.insiders} insiders bought ${r.total_value:,.0f} "
                                                   f"({r.first} → {r.last})" for r in clusters.itertuples()))
    return v.view(f"{t} Insider Activity", hint, err, cl,
                  v.table(net, [("window", "Window", "text"), ("buy_value", "Bought", "money"),
                                ("sell_value", "Sold", "money"), ("net_value", "Net", "money"),
                                ("buyers", "Buyers", "int"), ("sellers", "Sellers", "int")]),
                  chart, _filter_form(ctx, {"days": 365}),
                  v.table(df, INSIDER_COLS, empty="No insider transactions match (noise filtered)."),
                  ticker=t, source="SEC EDGAR Form 4")


@panel("form4_feed", "Live Insider Feed", commands=["INSFEED", "LIVEINS", "QUIVER"], refresh=120, size="xl",
       category="Insiders", help="Market-wide live Form 4 feed (Quiver-style) with filters")
def form4_feed(ctx):
    hint = _sec_hint(ctx.s)
    err = None
    if not hint and ctx.param("pull", "1") == "1":
        _, err = attempt(lambda: ctx.s.edgar.ingest_current_form4(100), "SEC current feed")
    days = int(ctx.param("days", 7))
    df = ins.load_transactions(ctx.s.db, None, days=days, side=ctx.param("side") or None,
                               min_value=float(ctx.param("min_value")) if ctx.param("min_value") else None,
                               role=ctx.param("role") or None, include_noise=bool(ctx.param("noise")), by="filed_at",
                               limit=400)
    top = None
    if not df.empty:
        buys = df[df["code"] == "P"].groupby("ticker")["value"].sum().sort_values(ascending=False).head(12)
        if len(buys):
            top = v.bar_chart(list(buys.index), list(buys.values), title=f"Biggest insider buying, last {days}d",
                              y_fmt="money")
    return v.view("Live Insider Feed", hint, err, _filter_form(ctx, {"days": 7}), top,
                  v.table(df, INSIDER_COLS, empty="Nothing yet - the feed fills as new Form 4s are filed."),
                  source="SEC EDGAR current filings (Form 4), noise-filtered")


@panel("clusters", "Cluster Buys", commands=["CLUSTER", "CLUSTERS"], refresh=600, size="l", category="Insiders",
       help="3+ insiders buying within 14 days")
def clusters(ctx):
    days = int(ctx.param("days", 30))
    n = int(ctx.param("min", 3))
    df = ins.cluster_buys(ctx.s.db, days=days, min_insiders=n)
    blocks = [v.form("set_params", [{"name": "days", "label": "Days", "type": "number", "value": days},
                                    {"name": "min", "label": "Min insiders", "type": "number", "value": n}],
                     submit="Apply", inline=True),
              v.table(df, [("ticker", "Ticker", "ticker"), ("company", "Company", "text"),
                           ("insiders", "Insiders", "int"), ("total_value", "Total $", "money"),
                           ("first", "First", "date"), ("last", "Last", "date"), ("roles", "Roles", "text"),
                           ("names", "Names", "text")],
                      empty="No cluster buys in the local database. Open the live feed (INSFEED) or run the screener "
                            "refresh to pull more Form 4s.")]
    return v.view("Cluster Buys", *blocks, source="SEC Form 4 (open-market purchases, noise filtered)")


@panel("insider_scores", "Insider Scoring", commands=["ISCORE", "SCORE"], size="l", category="Insiders",
       help="Historical hit rate of each insider's purchases vs SPY")
def insider_scores(ctx):
    horizon = int(ctx.param("horizon", 63))
    df, err = attempt(lambda: ins.insider_scores(ctx.s.db, ctx.s.md, ticker=ctx.ticker, horizon=horizon,
                                         benchmark=ctx.s.cfg.get("app.benchmark", "SPY")),
                      "insider scoring", pd.DataFrame())
    return v.view(f"Insider Scoring {ctx.ticker or '(all)'}", err,
                  v.form("set_params", [{"name": "horizon", "label": "Horizon (trading days)", "type": "number",
                                         "value": horizon}], submit="Rescore", inline=True),
                  v.table(df, [("owner_name", "Insider", "text"), ("role", "Role", "text"), ("tickers", "Tickers", "text"),
                               ("buys", "Buys", "int"), ("hit_rate", "Hit rate", "pct"),
                               ("avg_excess", "Avg excess", "chg"), ("avg_return", "Avg return", "chg"),
                               ("score", "Score", "num"), ("last_buy", "Last buy", "date")],
                          empty="Needs insider purchases in the database (open INSIDERS for a ticker first)."),
                  v.text("Hit = stock beat SPY over the horizon after the purchase. Score shrinks small samples toward 50.",
                         cls="muted"), ticker=ctx.ticker)


@panel("congress", "Congress Trades", commands=["CONGRESS", "CONG", "PELOSI"], refresh=3600, size="l",
       category="Insiders", help="House & Senate periodic transaction reports")
def congress(ctx):
    c = Congress(ctx.s.http, ctx.s.cfg, ctx.s.db)
    status = job_status("congress_refresh")
    rows = c.trades(ticker=ctx.ticker if ctx.param("only_ticker", "1") == "1" and ctx.ticker else None,
                    member=ctx.param("member"))
    note = None
    if status and status["running"]:
        note = v.notice("Refreshing House/Senate disclosures…")
    elif status and status["error"]:
        note = v.error(status["error"])
    elif status and status["result"]:
        note = v.notice(f"Last refresh: {status['result']}")
    return v.view(f"Congress Trades {ctx.ticker or ''}".strip(), note,
                  v.buttons([{"label": "Refresh from House/Senate", "action": "congress_refresh", "payload": {}},
                             {"label": "All tickers", "params": {"only_ticker": "0"}},
                             {"label": "This ticker", "params": {"only_ticker": "1"}}]),
                  v.form("set_params", [{"name": "member", "label": "Member", "type": "text",
                                         "value": ctx.param("member", "")}], submit="Filter", inline=True),
                  v.table(rows, [("filed_at", "Filed", "date"), ("tx_date", "Traded", "date"), ("chamber", "Chamber", "text"),
                                 ("member", "Member", "text"), ("ticker", "Ticker", "ticker"), ("asset", "Asset", "text"),
                                 ("tx_type", "Type", "text"), ("amount", "Amount", "text"), ("owner", "Owner", "text"),
                                 ("url", "Report", "link")],
                          empty="No trades stored yet - press Refresh (House Clerk + Senate eFD, or Quiver with a key)."),
                  ticker=ctx.ticker, source="House Clerk, Senate eFD" + (", Quiver" if ctx.s.cfg.key("quiver") else ""))


@action("congress_refresh")
def act_congress_refresh(s, p):
    return {"message": background("congress_refresh", lambda: Congress(s.http, s.cfg, s.db).refresh()),
            "refresh": ["congress"]}


@panel("activists", "13D/13G Filings", commands=["HDS", "13D", "13G", "ACTIVIST"], refresh=1800, size="l",
       category="Insiders", help="Activist (13D) and passive 5%+ (13G) stakes")
def activists(ctx):
    hint = _sec_hint(ctx.s)
    if hint:
        return v.view("13D/13G", hint)
    if ctx.ticker and ctx.param("live", "0") != "1":
        rows, err = attempt(lambda: ctx.s.edgar.activist_filings(ctx.ticker), "SEC 13D/G", [])
        return v.view(f"{ctx.ticker} 13D/13G", err,
                      v.buttons([{"label": "Live market-wide feed", "params": {"live": "1"}}]),
                      v.table(rows, [("filed", "Filed", "date"), ("form", "Form", "text"), ("kind", "Kind", "text"),
                                     ("filer", "Filed by", "text"), ("url", "Document", "link")],
                              empty="No 13D/13G filings in the recent filing history."), ticker=ctx.ticker)
    rows, err = attempt(lambda: ctx.s.edgar.current_activist(40), "SEC current 13D/G", [])
    return v.view("13D/13G Live Feed", err,
                  v.buttons([{"label": "Back to ticker", "params": {"live": "0"}}]) if ctx.ticker else None,
                  v.table(rows, [("updated", "Filed", "datetime"), ("form", "Form", "text"),
                                 ("subject_name", "Subject company", "text"), ("filed_by_name", "Filed by", "text"),
                                 ("link", "Filing", "link")], empty="No filings in the current feed."))


@panel("whales", "13F Whale Tracker", commands=["13F", "WHALES", "WHALE"], size="xl", category="Insiders",
       help="Quarter-over-quarter changes of famous 13F filers", args_help="13F BERKSHIRE")
def whales(ctx):
    hint = _sec_hint(ctx.s)
    pick = (ctx.arg(0) or ctx.param("whale") or "").upper()
    menu = v.buttons([{"label": name, "params": {"whale": key}} for key, (name, _) in WHALES.items()],
                     title="Pick a filer (or 13F <CIK>)")
    if hint:
        return v.view("13F Whale Tracker", hint, menu)
    if not pick:
        if ctx.ticker:
            held = ctx.s.db.df("""SELECT h.filer_cik, h.period, h.value, h.shares, h.issuer FROM holdings_13f h
                                  JOIN cusip_map c ON c.cusip = h.cusip WHERE c.ticker = ? ORDER BY h.period DESC""",
                               (ctx.ticker,))
            names = {cik.lstrip("0"): name for name, cik in WHALES.values()}
            if not held.empty:
                held["filer"] = held["filer_cik"].map(lambda c: names.get(c, c))
            return v.view("13F Whale Tracker", menu,
                          v.table(held, [("filer", "Whale", "text"), ("period", "Period", "date"), ("shares", "Shares", "int"),
                                         ("value", "Value", "money")], title=f"Whales holding {ctx.ticker} (loaded filers)",
                                  empty="Open a whale above to load its holdings."))
        return v.view("13F Whale Tracker", menu)
    name, cik = WHALES.get(pick, (pick, pick))
    data, err = attempt(lambda: ctx.s.edgar.thirteen_f(cik, periods=2), "SEC 13F", [])
    if err or not data:
        return v.view(f"13F {name}", menu, err or v.error("No 13F-HR filings found."))
    cur = data[0]["holdings"].copy()
    prev = data[1]["holdings"].copy() if len(data) > 1 else pd.DataFrame(columns=cur.columns)
    key = ["cusip", "put_call"]
    m = cur.merge(prev[key + ["shares", "value"]], on=key, how="outer", suffixes=("", "_prev"))
    names = {**dict(zip(prev["cusip"], prev["issuer"])), **dict(zip(cur["cusip"], cur["issuer"]))}
    m["issuer"] = m["cusip"].map(names)
    m[["shares", "value", "shares_prev", "value_prev"]] = m[["shares", "value", "shares_prev", "value_prev"]].fillna(0)
    m["change_shares"] = m["shares"] - m["shares_prev"]
    m["change_pct"] = m.apply(lambda r: (r["shares"] / r["shares_prev"] - 1) if r["shares_prev"] else None, axis=1)

    def status(r):
        if r["shares_prev"] == 0:
            return "NEW"
        if r["shares"] == 0:
            return "SOLD OUT"
        if r["change_shares"] > 0:
            return "ADDED"
        if r["change_shares"] < 0:
            return "REDUCED"
        return "—"
    m["status"] = m.apply(status, axis=1)
    total = m["value"].sum()
    m["weight"] = m["value"] / total if total else 0
    tick, _ = attempt(lambda: ctx.s.figi.map_cusips(m.sort_values("value", ascending=False)["cusip"].head(60).tolist()),
                      "OpenFIGI", {})
    m["ticker"] = m["cusip"].map(tick or {})
    m = m.sort_values("value", ascending=False)
    changes = m[m["status"].isin(["NEW", "SOLD OUT", "ADDED", "REDUCED"])].copy()
    changes["abs_value_change"] = (changes["value"] - changes["value_prev"]).abs()
    changes = changes.sort_values("abs_value_change", ascending=False)
    cols = [("ticker", "Ticker", "ticker"), ("issuer", "Issuer", "text"), ("put_call", "P/C", "text"),
            ("status", "Status", "status"), ("shares", "Shares", "int"), ("change_shares", "Δ shares", "int"),
            ("change_pct", "Δ %", "chg"), ("value", "Value", "money"), ("weight", "Weight", "pct")]
    return v.view(f"13F {name}: {data[0]['period']} vs {data[1]['period'] if len(data) > 1 else '-'}", menu,
                  v.kv([("Filer", data[0]["filer"]), ("Period", data[0]["period"]), ("Filed", data[0]["filed"]),
                        ("Positions", int((m["shares"] > 0).sum())), ("Reported value", total),
                        ("New", int((m["status"] == "NEW").sum())), ("Sold out", int((m["status"] == "SOLD OUT").sum()))],
                       fmts={"Reported value": "money"}, cols=4),
                  v.row(v.table(changes.head(40), cols, title="Biggest changes"),
                        v.table(m[m["shares"] > 0].head(40), cols, title="Top holdings")),
                  source="SEC 13F-HR information tables; tickers via OpenFIGI")


@panel("short_interest", "Short Interest & Squeeze", commands=["SI", "SHORT", "SQUEEZE"], needs_ticker=True,
       refresh=1800, size="m", category="Insiders")
def short_interest(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    info, e1 = attempt(lambda: so.yahoo_info(t), "short interest (Yahoo)", {})
    bars, e2 = attempt(lambda: ctx.s.md.get_bars(t, period="6mo"), "prices", pd.DataFrame())
    sv, e3 = attempt(lambda: so.short_volume(ctx.s.http, ctx.s.db, t, 20), "FINRA short volume", pd.DataFrame())
    m = so.squeeze_metrics(info or {}, bars if bars is not None else pd.DataFrame(), sv)
    chart = None
    if sv is not None and not sv.empty:
        ser = pd.Series(sv["short_ratio"].values, index=pd.to_datetime(sv["date"])).sort_index()
        chart = v.line_chart({"Short volume / total": ser}, title="FINRA daily short-sale volume ratio", y_fmt="pct")
    return v.view(f"{t} Short Interest & Squeeze", e1, e2, e3,
                  v.kv([("Squeeze score", m["squeeze_score"]), ("Short % float", m["short_pct_float"]),
                        ("Days to cover", m["days_to_cover"]), ("Shares short", m["shares_short"]),
                        ("SI change vs prior month", m["short_interest_change"]), ("Float", m["float_shares"]),
                        ("Short vol ratio (5d)", m["short_volume_ratio_5d"]), ("Momentum 20d", m["momentum_20d"]),
                        ("Volume spike", m["volume_spike"]), ("Above 50d avg", m["above_50d_avg"])],
                       fmts={"Short % float": "pct", "Shares short": "big", "SI change vs prior month": "chg",
                             "Float": "big", "Short vol ratio (5d)": "pct", "Momentum 20d": "chg"}, cols=2),
                  chart, ticker=t, source="FINRA Reg SHO daily files, Yahoo short interest")


@panel("options", "Options & Unusual Activity", commands=["OPT", "OMON", "OPTIONS", "UOA"], needs_ticker=True,
       refresh=600, size="xl", category="Insiders", args_help="OPT [expiry YYYY-MM-DD]")
def options(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    unusual, e1 = attempt(lambda: so.unusual_options(t), "unusual options", {"unusual": pd.DataFrame(), "summary": {}})
    chain, e2 = attempt(lambda: so.option_chain(t, ctx.arg(0) or ctx.param("expiry")), "option chain",
                        ([], pd.DataFrame(), pd.DataFrame()))
    expiries, calls, puts = chain
    sm = unusual["summary"] if unusual else {}
    uw = None
    if ctx.s.cfg.key("unusual_whales"):
        f, err = attempt(lambda: so.unusual_whales_flow(ctx.s.http, ctx.s.cfg, t), "Unusual Whales", pd.DataFrame())
        uw = err or v.table(f, title="Unusual Whales flow alerts")
    ccols = [("strike", "Strike", "num"), ("lastPrice", "Last", "num"), ("bid", "Bid", "num"), ("ask", "Ask", "num"),
             ("volume", "Vol", "int"), ("openInterest", "OI", "int"), ("impliedVolatility", "IV", "pct"),
             ("inTheMoney", "ITM", "bool")]
    exp = calls["expiry"].iloc[0] if calls is not None and not calls.empty else None
    return v.view(f"{t} Options", e1, e2,
                  v.kv([("Put/call volume", sm.get("put_call_ratio")), ("Call volume", sm.get("call_volume")),
                        ("Put volume", sm.get("put_volume")), ("Call premium", sm.get("call_premium")),
                        ("Put premium", sm.get("put_premium")), ("Expiries scanned", sm.get("expiries_scanned"))],
                       fmts={"Call volume": "big", "Put volume": "big", "Call premium": "money", "Put premium": "money"},
                       cols=3),
                  v.table(unusual["unusual"] if unusual else None,
                          [("type", "Type", "side"), ("expiry", "Expiry", "date"), ("strike", "Strike", "num"),
                           ("lastPrice", "Last", "num"), ("volume", "Volume", "int"), ("openInterest", "OI", "int"),
                           ("vol_oi", "Vol/OI", "num"), ("impliedVolatility", "IV", "pct"), ("premium", "Premium", "money")],
                          title="Unusual activity (volume ≥ 500 and ≥ 2x open interest)", empty="Nothing unusual today."),
                  uw,
                  v.buttons([{"label": e, "params": {"expiry": e}} for e in (expiries or [])[:12]], title="Expiry"),
                  v.row(v.table(calls, ccols, title=f"Calls {exp or ''}"), v.table(puts, ccols, title=f"Puts {exp or ''}")),
                  ticker=t, source="Yahoo option chains (delayed)")

