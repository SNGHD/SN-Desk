"""Analysis panels: screener, risk, portfolio analytics, backtester, alerts, reports, morning brief."""
from __future__ import annotations

import json

import pandas as pd

from .. import view as v
from ..alerts import notify, rules
from ..analytics import portfolio as pf
from ..analytics import risk
from ..analytics import screener as sc
from ..backtest import STRATEGIES, BacktestEngine, insider_events_frame, walk_forward
from ..plugins import action, panel
from ..universe import SP100
from ._common import attempt, background, job_status, need_ticker, period_arg

SCREEN_COLS = [("ticker", "Ticker", "ticker"), ("name", "Name", "text"), ("sector", "Sector", "text"),
               ("price", "Price", "num"), ("market_cap", "Mkt cap", "big"), ("pe", "P/E", "num"),
               ("ret_1m", "1M", "chg"), ("ret_6m", "6M", "chg"), ("rsi14", "RSI", "num"),
               ("short_pct_float", "Short %", "pct"), ("insider_buys_30d", "Ins buys 30d", "int"),
               ("insider_buyers_30d", "Buyers 30d", "int"), ("insider_net_value_90d", "Ins net 90d", "money"),
               ("target_upside", "Upside", "chg")]


@panel("screener", "Screener", commands=["SCREEN", "EQS", "SCR"], size="xl", category="Analysis",
       help='e.g. SCREEN 3+ insider buys in 30 days, market cap over $1B', args_help="SCREEN <expression or preset>")
def screener(ctx):
    q = ctx.param("q") or " ".join(ctx.args)
    st = job_status("screener_refresh")
    note = None
    if st and st["running"]:
        note = v.notice("Refreshing universe metrics in the background…")
    elif st and st["error"]:
        note = v.error(st["error"])
    df, err = attempt(lambda: sc.run(ctx.s, q), "screen", (pd.DataFrame(), q))
    res, expr = df if isinstance(df, tuple) else (pd.DataFrame(), q)
    total = len(sc.load(ctx.s))
    form = v.form("set_params", [{"name": "q", "label": "Screen", "type": "text", "value": q,
                                  "placeholder": "3+ insider buys in 30 days, market cap over $1B"}],
                  submit="Run", inline=True)
    presets = v.buttons([{"label": label, "params": {"q": key}} for key, (label, _) in sc.PRESETS.items()], title="Presets")
    blocks = [note, form, presets, err]
    if total == 0:
        blocks.append(v.notice("No metrics yet. Press 'Refresh universe' (S&P 100 + watchlist; takes a few minutes)."))
    else:
        blocks.append(v.text(f"{len(res)} of {total} match" + (f" · query: {expr}" if expr else ""), cls="muted"))
        blocks.append(v.table(res.sort_values("market_cap", ascending=False) if "market_cap" in res else res, SCREEN_COLS))
    blocks.append(v.buttons([{"label": "Refresh universe", "action": "screener_refresh", "payload": {}}]))
    blocks.append(v.text("Fields: " + ", ".join(sorted(c for c in sc.load(ctx.s).columns if c not in ("asof",)))
                         if total else "", cls="muted small"))
    return v.view("Equity Screener", *blocks, source="screener_metrics (refreshed daily) + SEC insider data")


@action("screener_refresh")
def act_screener_refresh(s, p):
    return {"message": background("screener_refresh", lambda: sc.refresh_universe(s)), "refresh": ["screener"]}


@panel("risk", "Risk Metrics", commands=["RISK", "HRA", "VAR"], needs_ticker=True, size="l", category="Analysis",
       help="Volatility, beta, drawdown, Sharpe, VaR for one security", args_help="RISK [1Y 3Y 5Y]")
def risk_panel(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    period = period_arg(ctx, "3y") if ctx.args or ctx.param("period") else "3y"
    bench = ctx.s.cfg.get("app.benchmark", "SPY")
    px, err = attempt(lambda: ctx.s.md.get_closes([t, bench], period=period, field_name="adj_close"), "prices",
                      pd.DataFrame())
    if err or px is None or t not in px:
        return v.view(f"{t} Risk", err or v.error("No price data."), ticker=t)
    m = risk.summary(px[t], px.get(bench), rf=float(ctx.s.cfg.get("app.risk_free_rate", 0.04)))
    keys = [("total_return", "Total return", "chg"), ("cagr", "CAGR", "pct"), ("volatility", "Volatility", "pct"),
            ("sharpe", "Sharpe", "num"), ("sortino", "Sortino", "num"), ("calmar", "Calmar", "num"),
            ("max_drawdown", "Max drawdown", "pct"), ("duration_days", "DD duration (days)", "int"),
            ("beta", f"Beta vs {bench}", "num"), ("correlation", "Correlation", "num"), ("alpha", "Alpha (ann.)", "chg"),
            ("tracking_error", "Tracking error", "pct"), ("information_ratio", "Information ratio", "num"),
            ("var95_1d", "1d VaR 95% (hist)", "pct"), ("cvar95_1d", "1d CVaR 95%", "pct"),
            ("var99_1d", "1d VaR 99%", "pct"), ("param_var95_1d", "1d VaR 95% (normal)", "pct")]
    dd = risk.drawdown(px[t])
    return v.view(f"{t} Risk ({period.upper()})",
                  v.buttons([{"label": p.upper(), "params": {"period": p}} for p in ("1y", "3y", "5y", "10y")]),
                  v.kv([(label, m.get(k)) for k, label, _ in keys], fmts={label: f for _, label, f in keys}, cols=2),
                  v.line_chart({"Drawdown": dd}, title="Drawdown", y_fmt="pct", area=True),
                  v.line_chart({"21d vol": risk.rolling_vol(px[t])}, title="Rolling volatility (annualised)", y_fmt="pct"),
                  ticker=t, source=ctx.s.md.name)


def _portfolio_prices(ctx, period="1y"):
    positions = ctx.s.broker.get_positions()
    if not positions:
        return None, None, positions
    w = pf.weights_from_positions(positions)
    px = ctx.s.md.get_closes(list(w.index), period=period, field_name="adj_close").ffill().dropna()
    return w, px, positions


@panel("portfolio_risk", "Portfolio Risk", commands=["PRISK", "PORTRISK", "CORR"], size="xl", category="Analysis",
       help="Correlation matrix, risk attribution, portfolio VaR of the paper portfolio")
def portfolio_risk(ctx):
    w, px, positions = _portfolio_prices(ctx)
    if w is None:
        return v.view("Portfolio Risk", v.notice("No open paper positions yet."))
    if px.empty or len(px) < 30:
        return v.view("Portfolio Risk", v.error("Not enough price history for the holdings."))
    att = pf.risk_attribution(px, w)
    port = (px.pct_change(fill_method=None).dropna() @ w)
    port_px = (1 + port).cumprod()
    m = risk.summary(port_px, None, rf=float(ctx.s.cfg.get("app.risk_free_rate", 0.04)))
    eq = ctx.s.broker.get_balance().equity
    return v.view("Portfolio Risk",
                  v.kv([("Volatility", m["volatility"]), ("Sharpe (1y, current weights)", m["sharpe"]),
                        ("Max drawdown", m["max_drawdown"]), ("1d VaR 95%", m["var95_1d"]),
                        ("1d VaR 95% ($)", (m["var95_1d"] or 0) * eq), ("1d CVaR 95%", m["cvar95_1d"])],
                       fmts={"Volatility": "pct", "Max drawdown": "pct", "1d VaR 95%": "pct", "1d VaR 95% ($)": "money",
                             "1d CVaR 95%": "pct"}, cols=3),
                  v.row(v.table(att, [("ticker", "Ticker", "ticker"), ("weight", "Weight", "pct"),
                                      ("volatility", "Vol", "pct"), ("marginal_risk", "Marginal", "num"),
                                      ("pct_of_risk", "% of risk", "pct")], title="Risk attribution"),
                        v.matrix(pf.correlation(px), title="Correlation")),
                  v.buttons([{"label": "Optimize", "command": "OPTIMIZE"}, {"label": "Stress test", "command": "STRESS"},
                             {"label": "Factors", "command": "FACTORS"}]))


@panel("optimize", "Portfolio Optimizer", commands=["OPTIMIZE", "OPT_PORT", "PORTOPT"], size="l", category="Analysis",
       help="Max-Sharpe, min-variance and risk-parity weights (long only)", args_help="OPTIMIZE [AAPL MSFT ...]")
def optimize(ctx):
    syms = [a.upper() for a in ctx.args] or ([x.strip().upper() for x in ctx.param("symbols", "").split()] if ctx.param("symbols") else [])
    if not syms:
        w, _, _ = _portfolio_prices(ctx)
        syms = list(w.index) if w is not None else ctx.s.watchlist()
    max_w = float(ctx.param("max_weight", 0.4))
    px, err = attempt(lambda: ctx.s.md.get_closes(syms, period=ctx.param("period", "3y"), field_name="adj_close").ffill().dropna(),
                      "prices", pd.DataFrame())
    form = v.form("set_params", [{"name": "symbols", "label": "Symbols", "type": "text", "value": " ".join(syms)},
                                 {"name": "max_weight", "label": "Max weight", "type": "number", "value": max_w, "step": "0.05"},
                                 {"name": "period", "label": "History", "type": "select", "options": ["1y", "3y", "5y"],
                                  "value": ctx.param("period", "3y")}], submit="Optimize", inline=True)
    if err or px is None or px.shape[1] < 2:
        return v.view("Portfolio Optimizer", form, err or v.notice("Need at least two symbols with history."))
    rf = float(ctx.s.cfg.get("app.risk_free_rate", 0.04))
    res = {m: pf.optimize(px, m, rf=rf, max_weight=max_w) for m in ("max_sharpe", "min_variance", "risk_parity")}
    rows = [{"ticker": t, **{m: r["weights"].get(t) for m, r in res.items()}} for t in px.columns]
    summ = [{"method": m, "expected_return": r["expected_return"], "volatility": r["volatility"], "sharpe": r["sharpe"]}
            for m, r in res.items()]
    fr = pf.efficient_frontier(px, 15, max_weight=1.0)
    return v.view("Portfolio Optimizer", form,
                  v.table(rows, [("ticker", "Ticker", "ticker"), ("max_sharpe", "Max Sharpe", "pct"),
                                 ("min_variance", "Min variance", "pct"), ("risk_parity", "Risk parity", "pct")],
                          title="Optimal weights"),
                  v.table(summ, [("method", "Method", "text"), ("expected_return", "Exp. return", "pct"),
                                 ("volatility", "Vol", "pct"), ("sharpe", "Sharpe", "num")], title="In-sample statistics"),
                  v.line_chart({"Efficient frontier (return vs vol)": pd.Series(fr["return"].values, index=fr["volatility"].values)}
                               if not fr.empty else {}, title="Efficient frontier (x = volatility)", y_fmt="pct"),
                  v.text("Historical estimates are noisy; treat weights as a starting point, not a forecast.", cls="muted"))


@panel("factors", "Factor Analysis", commands=["FACTORS", "FACTOR", "PORT_FACTORS"], size="l", category="Analysis",
       help="Regress returns on ETF-proxy factors (market, size, value, momentum, quality, low-vol, rates, credit)")
def factors(ctx):
    fac, err = attempt(lambda: pf.factor_returns(ctx.s.md, "3y"), "factor ETFs", pd.DataFrame())
    if err or fac is None or fac.empty:
        return v.view("Factor Analysis", err or v.error("Factor ETF data unavailable."))
    if ctx.ticker and ctx.param("portfolio", "0") != "1":
        px = ctx.s.md.get_closes([ctx.ticker], period="3y", field_name="adj_close")
        r = px[ctx.ticker].pct_change(fill_method=None) if ctx.ticker in px else pd.Series(dtype=float)
        label = ctx.ticker
    else:
        w, px, _ = _portfolio_prices(ctx, "3y")
        if w is None:
            return v.view("Factor Analysis", v.notice("Load a ticker or open positions first."))
        r = px.pct_change(fill_method=None).dropna() @ w
        label = "Paper portfolio"
    res = pf.factor_exposures(r, fac)
    if not res:
        return v.view("Factor Analysis", v.error("Not enough overlapping history."))
    ex = res["exposures"]
    return v.view(f"Factor Analysis - {label}",
                  v.buttons([{"label": "Ticker", "params": {"portfolio": "0"}}, {"label": "Portfolio", "params": {"portfolio": "1"}}]),
                  v.kv([("Alpha (annual)", res["alpha_annual"]), ("Alpha t-stat", res["alpha_t"]), ("R²", res["r2"]),
                        ("Observations", res["observations"])], fmts={"Alpha (annual)": "chg", "R²": "pct"}, cols=4),
                  v.bar_chart(list(ex["factor"]), list(ex["beta"]), title="Factor betas"),
                  v.table(ex, [("factor", "Factor", "text"), ("beta", "Beta", "num"), ("t_stat", "t-stat", "num")]),
                  v.text("Factors: MKT=SPY, SIZE=IWM−SPY, VALUE=IWD−IWF, MOM=MTUM−SPY, QUAL=QUAL−SPY, LOWVOL=USMV−SPY, "
                         "RATES=IEF, CREDIT=HYG−IEF.", cls="muted"), ticker=ctx.ticker)


@panel("stress", "Stress Tests", commands=["STRESS", "SCENARIO", "MARS"], size="l", category="Analysis",
       help='"What if 2008 happened again?" - replays historical crises on the portfolio')
def stress(ctx):
    w, _, positions = _portfolio_prices(ctx)
    label = "Paper portfolio"
    if w is None:
        if not ctx.ticker:
            return v.view("Stress Tests", v.notice("No positions - load a ticker to stress a single holding."))
        w = pd.Series({ctx.ticker: 1.0})
        label = ctx.ticker
        value = 10_000.0
    else:
        value = ctx.s.broker.get_balance().market_value
    df, err = attempt(lambda: pf.stress_test(ctx.s.md, w, portfolio_value=value), "stress test", pd.DataFrame())
    shock = float(ctx.param("shock", -0.2))
    return v.view(f"Stress Tests - {label}", err,
                  v.bar_chart(list(df["scenario"]), list(df["portfolio_return"]), title="Scenario return", y_fmt="pct")
                  if df is not None and not df.empty else None,
                  v.table(df, [("scenario", "Scenario", "text"), ("start", "From", "date"), ("end", "To", "date"),
                               ("spx_return", "S&P 500", "chg"), ("portfolio_return", "Portfolio", "chg"),
                               ("pnl", "P&L", "money"), ("proxied", "Proxied by beta", "text")]),
                  v.text(f"Holdings without data in a window use their 2-year beta × SPY. Positions value ${value:,.0f}. "
                         f"Custom shock: market {shock:+.0%}.", cls="muted"))


# ---------------------------------------------------------------- backtest
@panel("backtest", "Backtester", commands=["BT", "BACKTEST"], size="xl", category="Analysis",
       help="Bias-aware daily backtester with walk-forward option", args_help="BT sma_cross AAPL MSFT")
def backtest(ctx):
    p = ctx.params
    strat = p.get("strategy") or (ctx.arg(0) if ctx.arg(0) in STRATEGIES else "sma_cross")
    syms_default = " ".join(a.upper() for a in ctx.args if a not in STRATEGIES) or (ctx.ticker or "SPY")
    form = v.form("set_params", [
        {"name": "strategy", "label": "Strategy", "type": "select", "options": list(STRATEGIES), "value": strat},
        {"name": "symbols", "label": "Universe", "type": "text", "value": p.get("symbols") or syms_default,
         "placeholder": "AAPL MSFT or SP100"},
        {"name": "start", "label": "Start", "type": "date", "value": p.get("start") or "2018-01-01"},
        {"name": "end", "label": "End", "type": "date", "value": p.get("end") or ""},
        {"name": "params", "label": "Params (JSON)", "type": "text",
         "value": p.get("params") or json.dumps(STRATEGIES[strat].params)},
        {"name": "walk_forward", "label": "Walk-forward grid (JSON, optional)", "type": "text",
         "value": p.get("walk_forward") or "", "placeholder": '{"fast": [20, 50], "slow": [100, 200]}'},
        {"name": "run", "type": "hidden", "value": "1"},
    ], submit="Run backtest", title="Backtest")
    if p.get("run") != "1":
        return v.view("Backtester", form, v.text(
            "Orders fill at the next open with commissions, spread, slippage, impact and a volume cap. Splits and "
            "dividends are applied on raw prices; insider signals are used from their SEC filing time. Use a "
            "point-in-time universe file to avoid survivorship bias (see README).", cls="muted"))
    raw = p.get("symbols") or syms_default
    syms = SP100 if raw.strip().upper() == "SP100" else [x.upper() for x in raw.replace(",", " ").split()]
    try:
        params = json.loads(p.get("params") or "{}")
    except json.JSONDecodeError as exc:
        return v.view("Backtester", form, v.error(f"Params must be JSON: {exc}"))
    events = {"insider_buys": insider_events_frame(ctx.s.db)} if strat == "insider_cluster" else {}
    if strat == "insider_cluster" and not events["insider_buys"].empty and raw.strip().upper() == "ALL":
        syms = sorted(events["insider_buys"]["ticker"].unique())

    bench_sym = ctx.s.cfg.get("app.benchmark", "SPY")

    def make(a, b):
        return BacktestEngine(ctx.s.md, a, b or None, universe=syms, costs=ctx.s.costs,
                              benchmark=bench_sym, rf=float(ctx.s.cfg.get("app.risk_free_rate", 0.04)), events=events)
    blocks = [form]
    if p.get("walk_forward"):
        try:
            grid = json.loads(p["walk_forward"])
        except json.JSONDecodeError as exc:
            return v.view("Backtester", form, v.error(f"Walk-forward grid must be JSON: {exc}"))
        wf, err = attempt(lambda: walk_forward(make, STRATEGIES[strat], grid, p.get("start") or "2018-01-01",
                                               p.get("end") or str(pd.Timestamp.today().date())), "walk-forward")
        if err:
            return v.view("Backtester", form, err)
        m = wf["metrics"]
        blocks += [v.kv([("OOS total return", m.get("total_return")), ("OOS CAGR", m.get("cagr")),
                         ("OOS Sharpe", m.get("sharpe")), ("OOS max DD", m.get("max_drawdown"))],
                        fmts={"OOS total return": "chg", "OOS CAGR": "pct", "OOS max DD": "pct"}, cols=4),
                   v.line_chart({"Out-of-sample equity": wf["equity"]}, title="Walk-forward (chained test windows)",
                                y_fmt="money"),
                   v.table(wf["folds"].assign(params=wf["folds"]["params"].map(json.dumps)) if not wf["folds"].empty else None,
                           title="Folds")]
        return v.view(f"Walk-forward {strat}", *blocks)
    res, err = attempt(lambda: make(p.get("start") or "2018-01-01", p.get("end")).run(STRATEGIES[strat](**params)),
                       "backtest")
    if err:
        return v.view("Backtester", form, err)
    m = res.metrics
    keys = [("total_return", "Total return", "chg"), ("benchmark_return", f"Benchmark ({bench_sym})", "chg"), ("cagr", "CAGR", "pct"),
            ("volatility", "Volatility", "pct"), ("sharpe", "Sharpe", "num"), ("sortino", "Sortino", "num"),
            ("max_drawdown", "Max drawdown", "pct"), ("benchmark_max_drawdown", "Bench max DD", "pct"),
            ("beta", "Beta", "num"), ("alpha", "Alpha", "chg"), ("trades", "Trades", "int"), ("turnover", "Turnover/yr", "num"),
            ("costs_paid", "Costs paid", "money"), ("exposure", "Avg exposure", "pct"), ("final_equity", "Final equity", "money")]
    blocks += [*[v.notice(w_) for w_ in res.warnings[:5]],
               v.kv([(label, m.get(k)) for k, label, _ in keys], fmts={label: f for _, label, f in keys}, cols=3),
               v.line_chart({"Strategy": res.equity, bench_sym: res.benchmark}, title="Equity", y_fmt="money"),
               v.line_chart({"Drawdown": risk.drawdown(res.equity)}, title="Drawdown", y_fmt="pct", area=True),
               v.table(res.trades.sort_values("date", ascending=False) if not res.trades.empty else res.trades,
                       [("date", "Date", "date"), ("symbol", "Symbol", "ticker"), ("side", "Side", "side"),
                        ("qty", "Qty", "num"), ("price", "Price", "num"), ("commission", "Comm", "money"),
                        ("slippage", "Slippage", "money"), ("note", "Note", "text")], title="Trades", max_rows=300)]
    return v.view(f"Backtest {strat} {', '.join(syms[:6])}{'…' if len(syms) > 6 else ''}", *blocks)


# ------------------------------------------------------------------- alerts
@panel("alerts", "Alerts", commands=["ALERTS", "ALRT", "ALERT"], refresh=60, size="l", category="Analysis",
       help="Price, insider, cluster, filing and news alerts pushed to Telegram/Discord/e-mail")
def alerts_panel(ctx):
    rows = rules.list_alerts(ctx.s)
    for r in rows:
        r["params"] = r["params"]
        r["_actions"] = [{"label": "Delete", "action": "alert_delete", "payload": {"id": r["id"]}}]
    log_rows = ctx.s.db.query("SELECT * FROM alert_log ORDER BY id DESC LIMIT 30")
    chans = notify.configured_channels(ctx.s)
    return v.view("Alerts",
                  v.form("alert_add", [
                      {"name": "kind", "label": "Kind", "type": "select", "options": rules.KINDS},
                      {"name": "symbol", "label": "Symbol", "type": "text", "value": ctx.ticker or ""},
                      {"name": "value", "label": "Level / pct / $ / keyword", "type": "text",
                       "placeholder": "200  |  0.05  |  100000  |  FDA"},
                      {"name": "channels", "label": "Channels", "type": "text", "value": ",".join(chans)},
                      {"name": "repeat", "label": "Repeat", "type": "checkbox"}], submit="Add alert", inline=True),
                  v.table(rows, [("id", "#", "int"), ("kind", "Kind", "text"), ("symbol", "Symbol", "ticker"),
                                 ("params", "Params", "text"), ("channels", "Channels", "text"),
                                 ("active", "Active", "bool"), ("last_triggered", "Last fired", "datetime")],
                          empty="No alerts yet."),
                  v.buttons([{"label": "Send test message", "action": "alert_test", "payload": {}}]),
                  v.table(log_rows, [("ts", "Time", "datetime"), ("message", "Message", "text"), ("channels", "Result", "text")],
                          title="Recent alerts"),
                  v.text("Configured channels: " + ", ".join(chans) + ". Add Telegram/Discord/SMTP settings in config.toml.",
                         cls="muted"))


@action("alert_add")
def act_alert_add(s, p):
    kind = p["kind"]
    val = (p.get("value") or "").strip()
    params = {"price_above": {"price": val}, "price_below": {"price": val}, "pct_move": {"pct": val or 0.05},
              "insider_buy": {"min_value": val or 100000}, "cluster_buy": {"min_insiders": val or 3},
              "filing": {"forms": val or "8-K"}, "news": {"keyword": val}}[kind]
    if kind in ("price_above", "price_below", "pct_move", "filing") and not p.get("symbol"):
        raise ValueError("this alert needs a symbol")
    chans = [c.strip() for c in (p.get("channels") or "ui").split(",") if c.strip()]
    aid = rules.add(s, kind, p.get("symbol"), params, chans, once=not p.get("repeat"))
    return {"message": f"Alert #{aid} added", "refresh": ["alerts"]}


@action("alert_delete")
def act_alert_delete(s, p):
    rules.remove(s, int(p["id"]))
    return {"message": "Alert deleted", "refresh": ["alerts"]}


@action("alert_test")
def act_alert_test(s, p):
    res = notify.send(s, "Test message from SN Desk", notify.configured_channels(s), subject="SN Desk test")
    return {"message": "Test sent: " + ", ".join(f"{k}={val}" for k, val in res.items())}


# ---------------------------------------------------------- reports/brief
@panel("report", "One-Click Report", commands=["REPORT", "RPT", "TEAR"], needs_ticker=True, size="m",
       category="Reports", help="Generate an HTML + PDF report for any stock or ETF")
def report(ctx):
    if (b := need_ticker(ctx)):
        return b
    t = ctx.ticker
    files = sorted(ctx.s.reports_dir.glob(f"{t.replace('^', '')}_*.html"), reverse=True)[:8]
    st = job_status(f"report_{t}")
    note = None
    if st and st["running"]:
        note = v.notice(f"Building the {t} report…")
    elif st and st["error"]:
        note = v.error(st["error"])
    rows = [{"file": f.name, "html": f"/reports/{f.name}",
             "pdf": f"/reports/{f.with_suffix('.pdf').name}" if f.with_suffix(".pdf").exists() else None} for f in files]
    return v.view(f"{t} Report", note,
                  v.buttons([{"label": f"Generate {t} report", "action": "report_generate", "payload": {"ticker": t}}]),
                  v.table(rows, [("file", "Report", "text"), ("html", "HTML", "link"), ("pdf", "PDF", "link")],
                          empty="No reports yet."), ticker=t, source="data/reports")


@action("report_generate")
def act_report(s, p):
    from ..reports import report as rep
    t = p["ticker"].upper()
    res = rep.generate(s, t)
    url = f"/reports/{res['html'].name}"
    gaps = f" ({len(res['errors'])} data gaps)" if res["errors"] else ""
    return {"message": f"{t} report ready{gaps}", "url": url, "refresh": ["report"]}


@panel("brief", "Morning Brief", commands=["BRIEF", "MORNING"], size="m", category="Reports",
       help="Watchlist, overnight news and insider moves - scheduled every weekday")
def brief(ctx):
    files = sorted(ctx.s.reports_dir.glob("morning_brief_*.html"), reverse=True)[:10]
    when = ctx.s.cfg.get("scheduler.morning_brief", "07:30")
    rows = [{"file": f.name, "open": f"/reports/{f.name}"} for f in files]
    return v.view("Morning Brief",
                  v.buttons([{"label": "Build now", "action": "brief_run", "payload": {"send": False}},
                             {"label": "Build & send", "action": "brief_run", "payload": {"send": True}}]),
                  v.text(f"Scheduled weekdays at {when} ({ctx.s.cfg.get('app.timezone')}). Channels: "
                         + ", ".join(notify.configured_channels(ctx.s)), cls="muted"),
                  v.table(rows, [("file", "Brief", "text"), ("open", "Open", "link")], empty="No briefs yet."))


@action("brief_run")
def act_brief(s, p):
    from ..reports import brief as b
    res = b.run(s, send=bool(p.get("send")))
    return {"message": "Morning brief ready" + (f" - sent: {res['sent']}" if res["sent"] else ""),
            "url": f"/reports/{res['html'].name}", "refresh": ["brief"]}
