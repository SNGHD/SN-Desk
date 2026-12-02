"""Stock research panels: description, chart, news, analysts, fundamentals, comparison,
calendars, market overview, sentiment, peers/supply chain, filings and the AI analyst."""
from __future__ import annotations

import json

import pandas as pd

from .. import view as v
from ..plugins import action, panel
from ..sources import news as newsmod
from ..sources import research as rs
from ..sources import sentiment as sent
from ..universe import COMMODITIES, CRYPTO, FUTURES, FX, INDICES, SECTORS
from ..util import iso
from ._common import attempt, need_ticker, period_arg


@panel("des", "Description", commands=["DES", "Q", "QUOTE"], needs_ticker=True, refresh=60, size="m",
       category="Research", help="Company/ETF description and key statistics")
def des(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    stats, err = attempt(lambda: rs.key_stats(ctx.s, t), "key stats", {})
    blocks = [err, v.kv([(k, val) for k, val in (stats or {}).items() if val not in (None, "")],
                        fmts=rs.STAT_FMTS, cols=2)]
    desc = rs.description(t)
    if desc:
        blocks.append(v.text(desc[:1200] + ("…" if len(desc) > 1200 else ""), cls="muted"))
    if (stats or {}).get("Type") == "ETF":
        h = rs.etf_holdings(t)
        if not h.empty:
            blocks.append(v.table(h, title="Top holdings"))
    blocks.append(v.buttons([{"label": c, "command": f"{t} {c}"} for c in
                             ("GP", "N", "INSIDERS", "ANR", "FA", "OPT", "SI", "RISK", "AI", "REPORT")]))
    return v.view(f"{t} {(stats or {}).get('Name') or ''}".strip(), *blocks, ticker=t, source=ctx.s.md.name)


@panel("chart", "Price Chart", commands=["GP", "GIP", "CHART", "G"], needs_ticker=True, refresh=60, size="l",
       category="Research", help="Candles with 20/50/200-day averages", args_help="GP [1D 5D 1M 6M YTD 1Y 5Y MAX]")
def chart(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    period = period_arg(ctx, "1y")
    interval = {"1d": "5m", "5d": "30m", "1mo": "1d"}.get(period, "1d" if period not in ("5y", "10y", "max") else "1wk")
    bars, err = attempt(lambda: ctx.s.md.get_bars(t, period=period, interval=interval), "prices", pd.DataFrame())
    if err or bars is None or bars.empty:
        return v.view(f"{t} Chart", err or v.error("No price data."), ticker=t)
    long, _ = attempt(lambda: ctx.s.md.get_bars(t, period="2y"), "prices", pd.DataFrame())
    overlays = {}
    if interval in ("1d",) and long is not None and not long.empty:
        for n in (20, 50, 200):
            overlays[f"SMA{n}"] = long["close"].rolling(n).mean().reindex(bars.index)
    last = bars["close"].iloc[-1]
    first = bars["close"].iloc[0]
    periods = v.buttons([{"label": p.upper(), "params": {"period": p}} for p in
                         ("1d", "5d", "1mo", "6mo", "ytd", "1y", "5y", "max")])
    return v.view(f"{t} {period.upper()}  {last:,.2f}  ({last / first - 1:+.2%})", periods,
                  v.candles(bars, overlays=overlays, height=340), ticker=t, source=ctx.s.md.name)


@panel("news", "News", commands=["N", "NEWS", "CN"], needs_ticker=False, refresh=300, size="l", category="Research",
       help="Per-stock news (Finnhub/Alpaca/Yahoo/RSS) plus SEC 8-K filings")
def news(ctx):
    t = ctx.ticker if ctx.param("all", "0") != "1" else None
    res = None
    if t:
        res, _ = attempt(lambda: newsmod.refresh(ctx.s, t), "news refresh", {})
    df = newsmod.latest(ctx.s, t, limit=150)
    tone = None
    if not df.empty:
        tone = v.kv([("Articles", len(df)), ("Avg tone", float(df["sentiment"].mean())),
                     ("Positive", int((df["sentiment"] > 0).sum())), ("Negative", int((df["sentiment"] < 0).sum()))],
                    cols=4)
    srcs = ", ".join(f"{k}: {val}" for k, val in (res or {}).items()) if res else None
    return v.view(f"{t or 'All'} News", tone,
                  v.buttons([{"label": "All tickers", "params": {"all": "1"}},
                             {"label": "This ticker", "params": {"all": "0"}}]) if ctx.ticker else None,
                  v.table(df, [("ts", "Time", "datetime"), ("ticker", "Tkr", "ticker"), ("headline", "Headline", "text"),
                               ("source", "Source", "text"), ("sentiment", "Tone", "tone"), ("url", "Link", "link")],
                          empty="No news yet. Add a Finnhub/Alpaca key for richer coverage."),
                  ticker=t, source=srcs or "local news store", note="Live push via Alpaca websocket if enabled")


@panel("analysts", "Analyst Ratings", commands=["ANR", "ANALYST", "RATINGS_EQ", "EE"], needs_ticker=True,
       refresh=3600, size="l", category="Research", help="Recommendation trend, price targets, up/downgrades")
def analysts(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    a, err = attempt(lambda: rs.analysts(ctx.s, t), "analyst data", {})
    a = a or {}
    cons, tg = a.get("consensus") or {}, a.get("targets") or {}
    trend = a.get("trend")
    chart = None
    if isinstance(trend, pd.DataFrame) and not trend.empty:
        chart = v.bar_chart([f"{r['period']}" for _, r in trend.iterrows()],
                            [r["score"] for _, r in trend.iterrows()], title="Consensus score (1 = strong buy … 5 = sell)",
                            colors="neutral")
    upside = (tg.get("mean") / tg.get("current") - 1) if tg.get("mean") and tg.get("current") else None
    return v.view(f"{t} Analyst Ratings", err,
                  v.kv([("Consensus", cons.get("current")), ("Score", cons.get("score")),
                        ("Δ score 1m", cons.get("change_1m")), ("Δ score 3m", cons.get("change_3m")),
                        ("Target mean", tg.get("mean")), ("Target median", tg.get("median")),
                        ("Target low", tg.get("low")), ("Target high", tg.get("high")), ("Upside to mean", upside),
                        ("Price", tg.get("current"))], fmts={"Upside to mean": "chg"}, cols=2),
                  chart,
                  v.table(trend, [("period", "Period", "text"), ("strong_buy", "Strong buy", "int"), ("buy", "Buy", "int"),
                                  ("hold", "Hold", "int"), ("sell", "Sell", "int"), ("strong_sell", "Strong sell", "int"),
                                  ("consensus", "Consensus", "text")], title="Recommendation trend"),
                  v.table(a.get("changes"), [("date", "Date", "date"), ("firm", "Firm", "text"), ("action", "Action", "status"),
                                             ("from_grade", "From", "text"), ("to_grade", "To", "text"),
                                             ("pt_action", "PT action", "text"), ("prior_target", "Prior PT", "num"),
                                             ("price_target", "PT", "num")], title="Upgrades / downgrades"),
                  ticker=t, source="Yahoo" + (", Finnhub" if ctx.s.finnhub.enabled else "") + (", FMP" if ctx.s.fmp.enabled else ""))


@panel("fundamentals", "Fundamentals", commands=["FA", "FIN", "FUND"], needs_ticker=True, refresh=0, size="xl",
       category="Research", help="Income statement, balance sheet, cash flow and ratios", args_help="FA [Q]")
def fundamentals(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    q = (ctx.arg(0) or "").upper() in ("Q", "QTR", "QUARTERLY") or ctx.param("q") == "1"
    st, err = attempt(lambda: rs.statements(t, quarterly=q), "statements", {})
    blocks = [err, v.buttons([{"label": "Annual", "params": {"q": "0"}}, {"label": "Quarterly", "params": {"q": "1"}}])]
    for key, title in (("income", "Income statement"), ("balance", "Balance sheet"), ("cashflow", "Cash flow")):
        df = (st or {}).get(key)
        if df is None or df.empty:
            continue
        tbl = df.reset_index().rename(columns={"index": "item"})
        cols = [("item", "", "text")] + [(c, c, "big") for c in df.columns]
        blocks.append(v.table(tbl, cols, title=title))
    ra = rs.ratios(st or {})
    if not ra.empty:
        blocks.append(v.table(ra.reset_index().rename(columns={"index": "ratio"}),
                              [("ratio", "Ratio", "text")] + [(c, c, "num") for c in ra.columns], title="Ratios"))
    return v.view(f"{t} Fundamentals ({'quarterly' if q else 'annual'})", *blocks, ticker=t,
                  source="Yahoo financial statements")


@panel("compare", "Compare", commands=["COMP", "COMPARE", "RV"], needs_ticker=False, size="xl", category="Research",
       help="Rebased performance, valuation side by side, correlation", args_help="COMP AAPL MSFT GOOGL [1Y]")
def compare(ctx):
    syms = [a.upper() for a in ctx.args if a.upper() not in ("1D", "5D", "1M", "3M", "6M", "YTD", "1Y", "2Y", "5Y", "10Y", "MAX")]
    if ctx.param("symbols"):
        syms = [x.strip().upper() for x in ctx.param("symbols").replace(",", " ").split()]
    if ctx.ticker and ctx.ticker not in syms:
        syms = [ctx.ticker] + syms
    period = period_arg(ctx, "1y")
    form = v.form("set_params", [{"name": "symbols", "label": "Symbols", "type": "text", "value": " ".join(syms)},
                                 {"name": "period", "label": "Period", "type": "select",
                                  "options": ["3mo", "6mo", "ytd", "1y", "2y", "5y"], "value": period}],
                  submit="Compare", inline=True)
    if len(syms) < 2:
        return v.view("Compare", form, v.notice("Enter two or more symbols, e.g. COMP AAPL MSFT NVDA 1Y"))
    res, err = attempt(lambda: rs.compare(ctx.s, syms, period), "comparison", {})
    if err:
        return v.view("Compare", form, err)
    tbl_cols = [("ticker", "Ticker", "ticker"), ("return", "Return", "chg"), ("volatility", "Vol", "pct"),
                ("market_cap", "Mkt cap", "big"), ("pe", "P/E", "num"), ("fwd_pe", "Fwd P/E", "num"), ("ps", "P/S", "num"),
                ("pb", "P/B", "num"), ("ev_ebitda", "EV/EBITDA", "num"), ("net_margin", "Net margin", "pct"),
                ("roe", "ROE", "pct"), ("rev_growth", "Rev growth", "pct"), ("div_yield", "Yield", "pct"), ("beta", "Beta", "num")]
    return v.view(f"Compare {' vs '.join(syms)} ({period.upper()})", form,
                  v.line_chart(res["rebased"], title="Rebased to 100", height=260),
                  v.table(res["table"], tbl_cols, title="Valuation & fundamentals"),
                  v.matrix(res["corr"], title="Correlation of daily returns", fmt="num"),
                  source=ctx.s.md.name)


@panel("earnings", "Earnings Calendar", commands=["ERN", "EARNINGS", "EVTS"], refresh=3600, size="m",
       category="Research")
def earnings(ctx):
    syms = [ctx.ticker] if ctx.ticker and ctx.param("wl", "1") == "0" else ctx.s.watchlist()
    days = int(ctx.param("days", 21))
    df, err = attempt(lambda: rs.earnings_calendar(ctx.s, syms, days=days), "earnings calendar", pd.DataFrame())
    return v.view("Earnings Calendar", err,
                  v.table(df, [("date", "Date", "date"), ("ticker", "Ticker", "ticker"), ("time", "Time", "text"),
                               ("eps_est", "EPS est", "num"), ("eps_actual", "EPS act", "num"),
                               ("rev_est", "Rev est", "big"), ("source", "Src", "text")],
                          empty="No earnings found (watchlist via Yahoo; add a Finnhub key for the full market)."),
                  source="Finnhub" if ctx.s.finnhub.enabled else "Yahoo (watchlist only)")


@panel("economic", "Economic Calendar", commands=["ECO", "ECON"], refresh=3600, size="m", category="Research")
def economic(ctx):
    df, err = attempt(lambda: rs.economic_calendar(ctx.s, int(ctx.param("days", 14))), "economic calendar", pd.DataFrame())
    if df is not None and not df.empty and "key_release" in df and ctx.param("all", "0") != "1":
        df = df[df["key_release"]]
    return v.view("Economic Calendar", err,
                  v.buttons([{"label": "Key releases", "params": {"all": "0"}}, {"label": "All releases", "params": {"all": "1"}}]),
                  v.table(df, empty="No releases (needs a free FRED key, or a Finnhub plan with the economic calendar)."),
                  source="FRED release calendar")


def _quotes_panel(ctx, title, mapping, heat=False):
    df, err = attempt(lambda: rs.quotes_table(ctx.s, mapping), title, pd.DataFrame())
    blocks = [err]
    if heat and df is not None and not df.empty:
        blocks.append(v.heatmap([{"label": r["name"], "sub": r["symbol"], "value": r["change_pct"], "ticker": r["symbol"]}
                                 for _, r in df.iterrows()]))
    blocks.append(v.table(df, [("symbol", "Symbol", "ticker"), ("name", "Name", "text"), ("last", "Last", "num"),
                               ("change", "Chg", "num"), ("change_pct", "Chg %", "chg")]))
    return v.view(title, *blocks, source=ctx.s.md.name)


@panel("world_indices", "World Indices", commands=["WEI", "INDICES", "WI"], refresh=60, size="m", category="Markets")
def world_indices(ctx):
    return _quotes_panel(ctx, "World Equity Indices", INDICES, heat=True)


@panel("sectors", "Sector Heatmap", commands=["HEAT", "SECTORS", "IMAP"], refresh=60, size="m", category="Markets")
def sectors(ctx):
    return _quotes_panel(ctx, "US Sector Heatmap (SPDR ETFs)", SECTORS, heat=True)


@panel("fx", "Currencies", commands=["FX", "FXC", "WCR"], refresh=60, size="m", category="Markets")
def fx(ctx):
    return _quotes_panel(ctx, "Currencies", FX)


@panel("commodities", "Commodities", commands=["CMDTY", "GLCO", "COMMODITIES"], refresh=60, size="m", category="Markets")
def commodities(ctx):
    return _quotes_panel(ctx, "Commodities (front-month futures)", COMMODITIES, heat=True)


@panel("futures", "Futures", commands=["FUT", "WIF", "FUTURES"], refresh=60, size="m", category="Markets")
def futures(ctx):
    return _quotes_panel(ctx, "Futures", FUTURES)


@panel("crypto", "Crypto", commands=["CRYPTO", "XBT", "BTC"], refresh=60, size="m", category="Markets")
def crypto(ctx):
    from ..sources.crypto import LIVE_PRICES, coingecko_markets
    df, err = attempt(lambda: coingecko_markets(ctx.s.http), "CoinGecko", pd.DataFrame())
    blocks = [err]
    if LIVE_PRICES:
        blocks.append(v.table([{"symbol": k, **val} for k, val in LIVE_PRICES.items()], title="Live stream"))
    if df is None or df.empty:
        return _quotes_panel(ctx, "Crypto", CRYPTO)
    blocks += [v.heatmap([{"label": r["name"], "sub": r["symbol"], "value": r["change_24h"]} for _, r in df.head(20).iterrows()]),
               v.table(df, [("symbol", "Sym", "text"), ("name", "Name", "text"), ("price", "Price", "num"),
                            ("change_24h", "24h", "chg"), ("change_7d", "7d", "chg"), ("market_cap", "Mkt cap", "big"),
                            ("volume_24h", "Vol 24h", "big")])]
    return v.view("Crypto", *blocks, source="CoinGecko")


@panel("movers", "Market Movers", commands=["MOV", "MOVERS", "TOP", "GAINERS"], refresh=120, size="m",
       category="Markets", help="Day gainers, losers and most active")
def movers(ctx):
    kind = ctx.param("kind", "day_gainers")
    df, err = attempt(lambda: rs.movers(ctx.s, kind), "movers", pd.DataFrame())
    return v.view({"day_gainers": "Top Gainers", "day_losers": "Top Losers", "most_actives": "Most Active"}.get(kind, kind),
                  err, v.buttons([{"label": "Gainers", "params": {"kind": "day_gainers"}},
                                  {"label": "Losers", "params": {"kind": "day_losers"}},
                                  {"label": "Most active", "params": {"kind": "most_actives"}}]),
                  v.table(df, [("ticker", "Ticker", "ticker"), ("name", "Name", "text"), ("last", "Last", "num"),
                               ("change_pct", "Chg", "chg"), ("volume", "Volume", "big"), ("market_cap", "Mkt cap", "big")]),
                  source="Yahoo screener")


@panel("overview", "Market Overview", commands=["MKT", "OVERVIEW", "BTMM"], refresh=120, size="xl", category="Markets",
       help="Indices, sectors, currencies, commodities and crypto at a glance")
def overview(ctx):
    def small(mapping, title, heat=False):
        df, err = attempt(lambda: rs.quotes_table(ctx.s, mapping), title, pd.DataFrame())
        if err:
            return err
        if heat:
            return v.heatmap([{"label": r["name"], "sub": r["symbol"], "value": r["change_pct"], "ticker": r["symbol"]}
                              for _, r in df.iterrows()], title=title)
        return v.table(df, [("name", title, "text"), ("last", "Last", "num"), ("change_pct", "Chg", "chg")])
    mv, _ = attempt(lambda: rs.movers(ctx.s, "day_gainers", 8), "gainers", pd.DataFrame())
    ls, _ = attempt(lambda: rs.movers(ctx.s, "day_losers", 8), "losers", pd.DataFrame())
    mcols = [("ticker", "Ticker", "ticker"), ("last", "Last", "num"), ("change_pct", "Chg", "chg")]
    return v.view("Market Overview", small(SECTORS, "Sectors", heat=True),
                  v.row(small(INDICES, "Index"), small(FX, "FX")),
                  v.row(small(COMMODITIES, "Commodity"), small(CRYPTO, "Crypto")),
                  v.row(v.table(mv, mcols, title="Gainers"), v.table(ls, mcols, title="Losers")), source=ctx.s.md.name)


@panel("sentiment", "Sentiment", commands=["SENT", "SENTIMENT", "SOCIAL"], needs_ticker=True, refresh=1800, size="l",
       category="Research", help="News tone, Reddit, StockTwits, Google Trends, GDELT")
def sentiment(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    attempt(lambda: newsmod.refresh(ctx.s, t), "news refresh")
    name = rs.info(t).get("shortName")
    sm = sent.summary(ctx.s, t, name)
    nt = sm.get("news") or {}
    rd = sm.get("reddit") or {}
    st = sm.get("stocktwits") or {}
    series = {}
    if isinstance(nt.get("daily"), pd.Series) and len(nt["daily"]):
        series["News tone"] = nt["daily"]
    if isinstance(sm.get("gdelt"), pd.Series) and len(sm["gdelt"]):
        series["GDELT tone /10"] = sm["gdelt"] / 10
    blocks = [v.kv([("Composite (-1..+1)", sm.get("composite")), ("News articles 30d", nt.get("articles")),
                    ("News tone", nt.get("avg_tone")), ("Reddit mentions 7d", rd.get("mentions_7d")),
                    ("Reddit tone", rd.get("avg_tone")), ("Reddit engagement", rd.get("engagement")),
                    ("StockTwits bull ratio", st.get("bull_ratio")), ("StockTwits watchers", st.get("watchlist_count"))],
                   fmts={"StockTwits bull ratio": "pct", "StockTwits watchers": "big"}, cols=2)]
    if series:
        blocks.append(v.line_chart(series, title="Tone over time", zero_line=True))
    if isinstance(sm.get("trends"), pd.Series) and len(sm["trends"]):
        blocks.append(v.line_chart({"Google Trends": sm["trends"]}, title="Search interest (3 months)"))
    if isinstance(rd.get("posts"), pd.DataFrame) and not rd["posts"].empty:
        blocks.append(v.table(rd["posts"].head(15), title="Reddit"))
    if isinstance(st.get("recent"), pd.DataFrame) and not st["recent"].empty:
        blocks.append(v.table(st["recent"], title="StockTwits"))
    if sm["errors"]:
        blocks.append(v.text("Unavailable: " + "; ".join(f"{k} ({e[:90]})" for k, e in sm["errors"].items()), cls="muted"))
    return v.view(f"{t} Sentiment", *blocks, ticker=t)


@panel("peers", "Peers & Supply Chain", commands=["PEERS", "SPLC", "RELS", "SUPPLY"], needs_ticker=True, size="xl",
       category="Research", help="Peer map and supply chain (manual entries + AI extraction from the 10-K)")
def peers(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    pr, err = attempt(lambda: rs.peers(ctx.s, t), "peers", [])
    links = ctx.s.db.query("SELECT * FROM supply_chain WHERE ticker=? ORDER BY relation, related", (t,))
    nodes = [{"id": t, "label": t, "group": "self"}]
    edges = []
    for p in pr or []:
        nodes.append({"id": p, "label": p, "group": "peer"})
        edges.append({"source": t, "target": p, "label": "peer"})
    for l in links:
        nid = l["related"].upper()
        if not any(n["id"] == nid for n in nodes):
            nodes.append({"id": nid, "label": l["related"], "group": l["relation"]})
        edges.append({"source": t, "target": nid, "label": l["relation"]})
    comp_table = None
    if pr:
        res, _ = attempt(lambda: rs.compare(ctx.s, [t] + list(pr)[:7], "1y"), "peer comparison", {})
        if res:
            comp_table = v.table(res["table"], [("ticker", "Ticker", "ticker"), ("return", "1Y", "chg"),
                                                ("market_cap", "Mkt cap", "big"), ("pe", "P/E", "num"),
                                                ("ps", "P/S", "num"), ("net_margin", "Net margin", "pct"),
                                                ("rev_growth", "Rev growth", "pct")], title="Peer comparison")
    for l in links:
        l["_actions"] = [{"label": "Delete", "action": "supply_delete", "payload": {"id": l["id"]}}]
    return v.view(f"{t} Peers & Supply Chain", err, v.graph(nodes, edges, center=t), comp_table,
                  v.table(links, [("relation", "Relation", "text"), ("related", "Company", "ticker"), ("note", "Note", "text"),
                                  ("source", "Source", "text")], title="Supply chain links",
                          empty="No supply-chain links yet. Add them below or extract from the 10-K with AI."),
                  v.form("supply_add", [{"name": "related", "label": "Company / ticker", "type": "text"},
                                        {"name": "relation", "label": "Relation", "type": "select",
                                         "options": ["supplier", "customer", "partner", "competitor"]},
                                        {"name": "note", "label": "Note", "type": "text"}],
                         submit="Add link", inline=True, extra={"ticker": t}),
                  v.buttons([{"label": "Extract from 10-K with AI", "action": "supply_ai", "payload": {"ticker": t}}]),
                  ticker=t, source="Finnhub peers" if ctx.s.finnhub.enabled else "same-industry names from the screener")


@action("supply_add")
def act_supply_add(s, p):
    if not p.get("related"):
        raise ValueError("company is required")
    s.db.execute("INSERT INTO supply_chain(ticker, related, relation, note, source, created_at) VALUES(?,?,?,?,?,?)",
                 (p["ticker"].upper(), p["related"].strip(), p.get("relation") or "supplier", p.get("note"), "manual", iso()))
    return {"message": "Link added", "refresh": ["peers"]}


@action("supply_delete")
def act_supply_delete(s, p):
    s.db.execute("DELETE FROM supply_chain WHERE id=?", (int(p["id"]),))
    return {"message": "Link deleted", "refresh": ["peers"]}


@action("supply_ai")
def act_supply_ai(s, p):
    t = p["ticker"].upper()
    items = s.ai.extract_supply_chain(t)
    for it in items:
        s.db.execute("INSERT INTO supply_chain(ticker, related, relation, note, source, created_at) VALUES(?,?,?,?,?,?)",
                     (t, it.get("ticker") or it.get("name"), it.get("relation", "partner"), it.get("note"), "AI (10-K)", iso()))
    return {"message": f"Added {len(items)} links from the 10-K", "refresh": ["peers"]}


@panel("filings", "SEC Filings", commands=["CF", "FILINGS", "SEC", "8K"], needs_ticker=True, refresh=900, size="l",
       category="Research", help="Recent SEC filings with 8-K item descriptions")
def filings(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    if not ctx.s.cfg.sec_user_agent_ok:
        return v.view(f"{t} Filings", v.error("Set [sec] user_agent in config.toml (SEC requires a contact e-mail)."))
    forms = ctx.param("forms")
    rows, err = attempt(lambda: ctx.s.edgar.recent_filings(t, set(forms.split(",")) if forms else None, limit=60), "SEC", [])
    from ..sources.sec import ITEMS_8K
    for r in rows or []:
        codes = [c.strip() for c in (r.get("items") or "").split(",") if c.strip()]
        r["what"] = "; ".join(ITEMS_8K.get(c, c) for c in codes) or r.get("description")
    return v.view(f"{t} SEC Filings", err,
                  v.buttons([{"label": "All", "params": {"forms": ""}}, {"label": "8-K", "params": {"forms": "8-K,8-K/A"}},
                             {"label": "10-K/10-Q", "params": {"forms": "10-K,10-Q"}},
                             {"label": "Proxy", "params": {"forms": "DEF 14A"}}]),
                  v.table(rows, [("filed", "Filed", "date"), ("form", "Form", "text"), ("what", "Description", "text"),
                                 ("report_date", "Period", "date"), ("url", "Document", "link")]),
                  ticker=t, source="SEC EDGAR")


# ----------------------------------------------------------------- AI panel
@panel("ai", "AI Analyst", commands=["AI", "ASK", "GPT", "CLAUDE"], needs_ticker=False, size="l", category="Research",
       help="Summarise 10-K/10-Q, flag risk-factor changes, summarise calls, answer questions",
       args_help="AI <question>  |  AAPL AI SUMMARY 10-Q  |  AAPL AI RISKS")
def ai(ctx):
    t = ctx.ticker
    s = ctx.s
    out = []
    if not s.ai.enabled:
        out.append(v.error("The AI analyst needs an Anthropic API key.", "Add it to [keys] anthropic in config.toml."))
    task = (ctx.param("task") or (ctx.arg(0) or "")).upper()
    if t and task in ("SUMMARY", "10-K", "10-Q", "SUM"):
        form = "10-Q" if "10-Q" in [a.upper() for a in ctx.args] or ctx.param("form") == "10-Q" or task == "10-Q" else "10-K"
        res, err = attempt(lambda: s.ai.summarize_filing(t, form), f"{form} summary")
        if res:
            out.append(v.text(res["summary"], title=f"{t} {form} filed {res['meta']['filed']}", markdown=True))
            out.append(v.link(res["meta"]["url"], "Open filing on SEC.gov"))
        out.append(err)
    elif t and task in ("RISKS", "RISK", "RISKDIFF", "1A"):
        res, err = attempt(lambda: s.ai.risk_factor_changes(t), "risk factor diff")
        if res:
            out.append(v.kv([("New 10-K", f"{res['new']['filed']} ({res['new']['report_date']})"),
                             ("Prior 10-K", f"{res['old']['filed']} ({res['old']['report_date']})"),
                             ("Paragraphs added/changed", len(res["added"])), ("Removed/changed", len(res["removed"]))]))
            if res["analysis"]:
                out.append(v.text(res["analysis"], title="What changed", markdown=True))
            out.append(v.table([{"paragraph": p[:600]} for p in res["added"][:25]], title="New or rewritten risk paragraphs",
                               empty="No material additions."))
            out.append(v.table([{"paragraph": p[:600]} for p in res["removed"][:15]], title="Removed paragraphs",
                               empty="Nothing removed."))
        out.append(err)
    answer = ctx.param("answer")
    if answer:
        out.append(v.text(answer, title=ctx.param("question") or "Answer", markdown=True))
    question = " ".join(ctx.args) if ctx.args and task not in ("SUMMARY", "10-K", "10-Q", "SUM", "RISKS", "RISK", "RISKDIFF", "1A") else ""
    out.append(v.buttons(([{"label": "Summarise latest 10-K", "params": {"task": "SUMMARY", "form": "10-K"}},
                           {"label": "Summarise latest 10-Q", "params": {"task": "SUMMARY", "form": "10-Q"}},
                           {"label": "Risk factor changes", "params": {"task": "RISKS"}}] if t else [])))
    out.append(v.form("ai_ask", [{"name": "question", "label": "Ask in plain English", "type": "textarea",
                                  "value": question, "placeholder": "e.g. What drove margins last quarter? "
                                                                    "Is insider selling unusual?"}],
                      submit="Ask", extra={"ticker": t}))
    out.append(v.form("ai_transcript", [{"name": "transcript", "label": "Paste an earnings call transcript",
                                         "type": "textarea", "placeholder": "Paste the full call text here"}],
                      submit="Summarise call", extra={"ticker": t}))
    return v.view(f"AI Analyst {t or ''}".strip(), *out, ticker=t, source=f"Anthropic {s.ai.model}")


def _ai_context(s, t: str | None) -> dict:
    from ..analytics import insiders as ins
    ctx: dict = {}
    if t:
        ctx["key_stats"], _ = attempt(lambda: rs.key_stats(s, t), "stats", {})
        ctx["insider_net"] = ins.net_activity(s.db, t)
        ctx["recent_insider_trades"] = ins.load_transactions(s.db, t, days=120).head(15)[
            ["tx_date", "owner_name", "role", "side", "shares", "price", "value"]].to_dict("records") \
            if not ins.load_transactions(s.db, t, days=120).empty else []
        n = newsmod.latest(s, t, limit=20)
        ctx["headlines"] = n[["ts", "headline", "source"]].to_dict("records") if not n.empty else []
        a, _ = attempt(lambda: rs.analysts(s, t), "analysts", {})
        ctx["analyst_consensus"] = (a or {}).get("consensus")
        ctx["price_targets"] = (a or {}).get("targets")
    ctx["paper_positions"] = [p.as_dict() for p in s.broker.get_positions(with_prices=False)]
    return json.loads(json.dumps(ctx, default=str))


@action("ai_ask")
def act_ai_ask(s, p):
    t = (p.get("ticker") or "").upper() or None
    q = (p.get("question") or "").strip()
    if not q:
        raise ValueError("type a question")
    answer = s.ai.ask(t, q, _ai_context(s, t))
    return {"message": "Answered", "open": {"panel": "ai", "ticker": t, "params": {"answer": answer, "question": q}}}


@action("ai_transcript")
def act_ai_transcript(s, p):
    t = (p.get("ticker") or "").upper() or "the company"
    text = (p.get("transcript") or "").strip()
    if len(text) < 200:
        raise ValueError("paste the full transcript (at least a few paragraphs)")
    answer = s.ai.summarize_transcript(t, text)
    return {"message": "Call summarised", "open": {"panel": "ai", "ticker": p.get("ticker"),
                                                   "params": {"answer": answer, "question": "Earnings call summary"}}}
