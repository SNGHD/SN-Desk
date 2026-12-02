"""Paper trading panels: portfolio, order ticket, blotter, fills, journal, balance history, replay."""
from __future__ import annotations

import pandas as pd

from .. import view as v
from ..broker import OrderError
from ..journal import MISTAKE_TYPES, Journal
from ..plugins import action, panel
from ..util import market_status
from ._common import attempt

ORDER_TYPES = [{"value": "market", "label": "Market"}, {"value": "limit", "label": "Limit"},
               {"value": "stop", "label": "Stop"}, {"value": "stop_limit", "label": "Stop limit"}]
SETUPS = ["", "breakout", "pullback", "insider cluster", "earnings", "news catalyst", "mean reversion", "momentum",
          "value", "macro", "other"]


def _order_form(ticker: str | None, account: str = "paper", action_name: str = "order") -> dict:
    return v.form(action_name, [
        {"name": "symbol", "label": "Symbol", "type": "text", "value": ticker or "", "placeholder": "AAPL"},
        {"name": "side", "label": "Side", "type": "select", "options": ["buy", "sell"], "value": "buy"},
        {"name": "qty", "label": "Qty", "type": "number", "value": "10", "step": "any"},
        {"name": "order_type", "label": "Type", "type": "select", "options": ORDER_TYPES, "value": "market"},
        {"name": "limit_price", "label": "Limit", "type": "number", "step": "any"},
        {"name": "stop_price", "label": "Stop", "type": "number", "step": "any"},
        {"name": "tif", "label": "TIF", "type": "select", "options": ["day", "gtc"], "value": "day"},
        {"name": "setup", "label": "Setup", "type": "select", "options": SETUPS},
        {"name": "note", "label": "Why I'm making this trade", "type": "textarea",
         "placeholder": "Thesis, catalyst, invalidation level…"},
    ], submit="Send order", title="Order ticket (paper money)", extra={"account": account})


def _balance_block(b: dict) -> dict:
    return v.kv([("Equity", b["equity"]), ("Cash", b["cash"]), ("Buying power", b["buying_power"]),
                 ("Market value", b["market_value"]), ("Unrealized P&L", b["unrealized_pnl"]),
                 ("Realized P&L", b["realized_pnl"]), ("Total return", b["total_return"]),
                 ("Commissions", b["commissions"]), ("Starting cash", b["starting_cash"]),
                 ("US market", market_status())],
                fmts={"Equity": "money", "Cash": "money", "Buying power": "money", "Market value": "money",
                      "Unrealized P&L": "money", "Realized P&L": "money", "Total return": "chg",
                      "Commissions": "money", "Starting cash": "money"}, cols=4)


def _positions_table(broker) -> dict:
    rows = []
    for p in broker.get_positions():
        d = p.as_dict()
        rows.append({"symbol": d["symbol"], "qty": d["qty"], "avg_cost": d["avg_cost"], "last": d["last_price"],
                     "day": d["day_change_pct"], "market_value": d["market_value"], "unrealized_pnl": d["unrealized_pnl"],
                     "unrealized_pct": d["unrealized_pct"], "realized_pnl": d["realized_pnl"],
                     "_actions": [{"label": "Close", "action": "close_position",
                                   "payload": {"symbol": d["symbol"], "account": broker.account},
                                   "confirm": f"Sell all {d['qty']:g} {d['symbol']} at market?"}]})
    return v.table(rows, [("symbol", "Symbol", "ticker"), ("qty", "Qty", "num"), ("avg_cost", "Avg cost", "num"),
                          ("last", "Last", "num"), ("day", "Day", "chg"), ("market_value", "Mkt value", "money"),
                          ("unrealized_pnl", "Unrl P&L", "money"), ("unrealized_pct", "Unrl %", "chg"),
                          ("realized_pnl", "Real P&L", "money")], title="Positions", empty="No open positions.")


@panel("portfolio", "Paper Portfolio", commands=["PORT", "PORTFOLIO", "POS"], refresh=30, size="l",
       category="Trading", help="Positions, cash and P&L of the paper account")
def portfolio(ctx):
    b = ctx.s.broker
    return v.view("Paper Portfolio", _balance_block(b.get_balance().as_dict()), _positions_table(b),
                  source="simulated broker (fake money)")


@panel("ticket", "Order Ticket", commands=["TKT", "TICKET", "ORDER"], size="s", category="Trading",
       help="Send a paper order with a journal note")
def ticket(ctx):
    blocks = [_order_form(ctx.ticker)]
    if ctx.ticker:
        q, err = attempt(lambda: ctx.s.md.get_quote(ctx.ticker), "quote")
        if q:
            blocks.insert(0, v.kv([("Last", q.last), ("Change", q.change_pct), ("Bid", q.bid), ("Ask", q.ask)],
                                  fmts={"Change": "chg"}, cols=4))
        elif err:
            blocks.insert(0, err)
    blocks.append(v.text("No shorting or margin in version one. Market orders wait for the US session unless "
                         "[paper] fill_when_market_closed = true.", cls="muted"))
    return v.view(f"Order Ticket {ctx.ticker or ''}".strip(), *blocks, ticker=ctx.ticker)


def _orders_rows(broker, orders):
    rows = []
    for o in orders:
        d = o.as_dict()
        d["_actions"] = ([{"label": "Cancel", "action": "cancel", "payload": {"id": o.id, "account": broker.account}}]
                         if o.is_open else [])
        d["detail"] = d.get("reject_reason") or d.get("status_detail") or ""
        rows.append(d)
    return rows


@panel("blotter", "Order Blotter", commands=["BLOT", "BLOTTER", "ORDERS"], refresh=15, size="l", category="Trading",
       help="All orders with status; cancel open orders")
def blotter(ctx):
    b = ctx.s.broker
    status = ctx.arg(0, "").lower() or None
    orders = b.get_orders("open" if status == "open" else None, symbol=ctx.param("symbol"))
    cols = [("id", "#", "int"), ("created_at", "Time", "datetime"), ("symbol", "Symbol", "ticker"),
            ("side", "Side", "side"), ("order_type", "Type", "text"), ("qty", "Qty", "num"),
            ("filled_qty", "Filled", "num"), ("avg_fill_price", "Avg px", "num"), ("limit_price", "Limit", "num"),
            ("stop_price", "Stop", "num"), ("tif", "TIF", "text"), ("status", "Status", "status"),
            ("detail", "Detail", "text")]
    return v.view("Order Blotter", v.table(_orders_rows(b, orders), cols, empty="No orders yet."),
                  source="orders are also logged to data/logs/orders.log")


@panel("fills", "Fills", commands=["FILLS", "EXEC"], refresh=30, size="m", category="Trading")
def fills(ctx):
    rows = ctx.s.broker.get_fills(symbol=ctx.param("symbol"))
    return v.view("Fills", v.table(rows, [("ts", "Time", "datetime"), ("order_id", "Order", "int"),
                                          ("symbol", "Symbol", "ticker"), ("side", "Side", "side"),
                                          ("qty", "Qty", "num"), ("price", "Price", "num"),
                                          ("commission", "Comm", "money"), ("slippage_cost", "Slippage", "money")],
                                   empty="No fills yet."))


@panel("journal", "Trade Journal", commands=["JRNL", "JOURNAL"], size="l", category="Trading",
       help="Why you made each trade; tag setups and mistakes")
def journal(ctx):
    j = Journal(ctx.s.db, "paper")
    rows = j.entries(symbol=ctx.ticker if ctx.param("only_ticker") else None)
    for r in rows:
        r["_actions"] = [{"label": "Review", "action": "journal_review_form", "payload": {"id": r["id"]}}]
    form = v.form("journal_add", [
        {"name": "symbol", "label": "Symbol", "type": "text", "value": ctx.ticker or ""},
        {"name": "setup", "label": "Setup", "type": "select", "options": SETUPS},
        {"name": "why", "label": "Note", "type": "textarea", "placeholder": "What I see, what I'll do, what proves me wrong"},
        {"name": "mistakes", "label": "Mistakes (comma separated)", "type": "text",
         "placeholder": ", ".join(MISTAKE_TYPES[:4])},
        {"name": "rating", "label": "Execution 1-5", "type": "number"},
    ], submit="Add note", title="New journal note")
    review = None
    rid = ctx.param("review")
    if rid:
        e = next((r for r in rows if str(r["id"]) == str(rid)), None)
        if e:
            review = v.form("journal_update", [
                {"name": "setup", "label": "Setup", "type": "select", "options": SETUPS, "value": e.get("setup") or ""},
                {"name": "mistakes", "label": "Mistakes", "type": "text", "value": e.get("mistakes") or "",
                 "placeholder": ", ".join(MISTAKE_TYPES)},
                {"name": "rating", "label": "Execution 1-5", "type": "number", "value": e.get("rating") or ""},
                {"name": "review", "label": "Post-trade review", "type": "textarea", "value": e.get("review") or ""},
            ], submit="Save review", title=f"Review entry #{rid} ({e.get('symbol') or ''})", extra={"id": rid})
    cols = [("id", "#", "int"), ("ts", "Time", "datetime"), ("symbol", "Symbol", "ticker"), ("side", "Side", "side"),
            ("qty", "Qty", "num"), ("status", "Order", "status"), ("setup", "Setup", "text"),
            ("why", "Why", "text"), ("mistakes", "Mistakes", "text"), ("rating", "Rating", "int"),
            ("review", "Review", "text")]
    return v.view("Trade Journal", review, v.table(rows, cols, empty="No journal entries yet - add a note to every order."),
                  form)


@panel("journal_stats", "Journal Analytics", commands=["JSTATS", "JA"], size="l", category="Trading",
       help="Win rate, average win vs loss, performance by setup and mistake")
def journal_stats(ctx):
    a = Journal(ctx.s.db, "paper").analytics()
    o = a["overall"]
    if not o.get("trades"):
        return v.view("Journal Analytics", v.notice("No closed round-trip trades yet. Stats appear after your first sell."))
    trips: pd.DataFrame = a["trips"]
    eq = trips.sort_values("exit_ts").assign(cum=lambda d: d["pnl"].cumsum())
    eq_series = pd.Series(eq["cum"].values, index=pd.to_datetime(eq["exit_ts"]))
    stat_cols = [("trades", "Trades", "int"), ("win_rate", "Win rate", "pct"), ("avg_win", "Avg win", "money"),
                 ("avg_loss", "Avg loss", "money"), ("payoff_ratio", "Payoff", "num"),
                 ("expectancy", "Expectancy", "money"), ("profit_factor", "Profit factor", "num"),
                 ("total_pnl", "Total P&L", "money"), ("avg_hold_days", "Avg hold (d)", "num")]
    return v.view(
        "Journal Analytics",
        v.kv([(label, o.get(k)) for k, label, _ in stat_cols], fmts={label: f for _, label, f in stat_cols}, cols=3),
        v.line_chart({"Cumulative P&L": eq_series}, title="Closed-trade P&L", y_fmt="money", area=True),
        v.row(v.table(a["by_setup"], [("setup", "Setup", "text")] + stat_cols[:2] + stat_cols[5:8], title="By setup"),
              v.table(a["by_mistake"], [("mistake", "Mistake", "text")] + stat_cols[:2] + stat_cols[7:8],
                      title="By mistake type", empty="No mistakes tagged.")),
        v.table(trips.sort_values("exit_ts", ascending=False),
                [("symbol", "Symbol", "ticker"), ("entry_ts", "Entry", "datetime"), ("exit_ts", "Exit", "datetime"),
                 ("qty", "Qty", "num"), ("entry_price", "In", "num"), ("exit_price", "Out", "num"),
                 ("pnl", "P&L", "money"), ("return_pct", "Return", "chg"), ("setup", "Setup", "text"),
                 ("mistakes", "Mistakes", "text")], title="Round trips"))


@panel("balance", "Balance History", commands=["BAL", "EQUITY"], refresh=300, size="m", category="Trading")
def balance(ctx):
    h = ctx.s.broker.balance_history()
    if not h:
        ctx.s.broker.snapshot_balance()
        h = ctx.s.broker.balance_history()
    df = pd.DataFrame(h)
    df["ts"] = pd.to_datetime(df["ts"])
    df = df.set_index("ts")
    return v.view("Balance History", v.line_chart({"Equity": df["equity"], "Cash": df["cash"]}, y_fmt="money", area=False),
                  v.table(df.reset_index().sort_values("ts", ascending=False).head(50),
                          [("ts", "Time", "datetime"), ("equity", "Equity", "money"), ("cash", "Cash", "money"),
                           ("market_value", "Positions", "money")]))


# ------------------------------------------------------------------ replay
@panel("replay", "Replay Mode", commands=["REPLAY"], size="xl", category="Trading",
       help="Replay a past trading day bar by bar and trade it as if live",
       args_help="REPLAY 2026-10-30 AAPL MSFT [5m]")
def replay(ctx):
    sess = ctx.s.replay
    start_form = v.form("replay_start", [
        {"name": "day", "label": "Day", "type": "date", "value": ctx.arg(0) if ctx.arg(0) and ctx.arg(0)[:2] == "20" else ""},
        {"name": "symbols", "label": "Symbols", "type": "text",
         "value": " ".join(a for a in ctx.args[1:] if not a.endswith("m")) or (ctx.ticker or "SPY")},
        {"name": "interval", "label": "Bars", "type": "select", "options": ["1m", "5m", "15m"],
         "value": next((a for a in ctx.args if a in ("1m", "5m", "15m")), "5m")},
    ], submit="Start replay", inline=True, title="New replay session")
    if not sess:
        return v.view("Replay Mode", start_form,
                      v.text("Pick a recent trading day (Yahoo keeps 1-minute bars ~30 days, 5/15-minute ~60 days). "
                             "The replay account is separate from your paper account; only completed bars are visible.",
                             cls="muted"))
    st = sess.state()
    sym = ctx.param("symbol") or (ctx.ticker if ctx.ticker in sess.symbols else sess.symbols[0])
    bars = sess.md.get_bars(sym)
    fills = pd.DataFrame(sess.broker.get_fills(symbol=sym))
    markers = [{"t": r["ts"], "side": r["side"], "price": r["price"]} for _, r in fills.iterrows()] if not fills.empty else []
    controls = v.buttons([{"label": "▶ 1 bar", "action": "replay_step", "payload": {"n": 1}},
                          {"label": "▶▶ 5 bars", "action": "replay_step", "payload": {"n": 5}},
                          {"label": "▶▶▶ 30 min", "action": "replay_step", "payload": {"minutes": 30}},
                          {"label": "Auto-play", "action": "replay_step", "payload": {"n": 1}, "autoplay": 1500},
                          {"label": "End session", "action": "replay_stop", "payload": {}}] +
                         [{"label": f"Show {s_}", "params": {"symbol": s_}} for s_ in sess.symbols if s_ != sym])
    qrows = [{"symbol": k, "last": q["last"], "change_pct": q["change_pct"]} for k, q in st["quotes"].items()]
    b = st["balance"]
    return v.view(
        f"Replay {st['day']} {st['clock']} ET  (bar {st['bar']}/{st['bars']}{' · finished' if st['finished'] else ''})",
        controls,
        v.candles(bars, title=f"{sym} {sess.interval}", markers=markers, height=320),
        v.row(v.table(qrows, [("symbol", "Symbol", "text"), ("last", "Last", "num"), ("change_pct", "vs open", "chg")]),
              v.kv([("Equity", b["equity"]), ("Cash", b["cash"]), ("Unrealized", b["unrealized_pnl"]),
                    ("Realized", b["realized_pnl"])], fmts={k: "money" for k in ("Equity", "Cash", "Unrealized", "Realized")})),
        _order_form(sym, account="replay", action_name="replay_order"),
        v.table(_orders_rows(sess.broker, sess.broker.get_orders()),
                [("id", "#", "int"), ("symbol", "Sym", "text"), ("side", "Side", "side"), ("order_type", "Type", "text"),
                 ("qty", "Qty", "num"), ("filled_qty", "Filled", "num"), ("avg_fill_price", "Px", "num"),
                 ("status", "Status", "status"), ("detail", "Detail", "text")], title="Replay orders"),
        start_form, source="replay (historical bars)")


# ------------------------------------------------------------------ actions
def _broker_for(s, payload):
    if payload.get("account") == "replay":
        if not s.replay:
            raise OrderError("no replay session running")
        return s.replay.broker
    return s.broker


@action("order")
def act_order(s, p):
    o = _broker_for(s, p).place_order(p.get("symbol"), p.get("side", "buy"), p.get("qty") or 0,
                                      p.get("order_type", "market"), p.get("limit_price"), p.get("stop_price"),
                                      p.get("tif", "day"), note=(p.get("note") or None), setup=(p.get("setup") or None))
    msg = f"#{o.id} {o.side.upper()} {o.qty:g} {o.symbol} {o.order_type}: {o.status.upper()}"
    if o.reject_reason:
        msg += f" - {o.reject_reason}"
    elif o.status_detail:
        msg += f" ({o.status_detail})"
    elif o.avg_fill_price:
        msg += f" @ {o.avg_fill_price:.2f}"
    return {"message": msg, "ok": o.status != "rejected", "refresh": ["portfolio", "blotter", "fills", "journal", "journal_stats", "replay"]}


@action("replay_order")
def act_replay_order(s, p):
    return act_order(s, {**p, "account": "replay"})


@action("cancel")
def act_cancel(s, p):
    o = _broker_for(s, p).cancel_order(int(p["id"]))
    return {"message": f"Order #{o.id} cancelled", "refresh": ["blotter", "portfolio", "replay"]}


@action("close_position")
def act_close(s, p):
    b = _broker_for(s, p)
    pos = next((x for x in b.get_positions(with_prices=False) if x.symbol == p["symbol"]), None)
    if not pos:
        raise OrderError(f"no {p['symbol']} position")
    o = b.place_order(pos.symbol, "sell", pos.qty, "market", note="close position")
    return {"message": f"#{o.id} SELL {o.qty:g} {o.symbol}: {o.status}", "refresh": ["portfolio", "blotter"]}


@action("account_reset")
def act_reset(s, p):
    cash = float(p.get("starting_cash") or s.cfg.get("paper.starting_cash", 100_000))
    s.broker.reset(cash)
    return {"message": f"Paper account reset to ${cash:,.0f}", "refresh": "all"}


@action("journal_add")
def act_journal_add(s, p):
    rating = int(p["rating"]) if str(p.get("rating") or "").strip() else None
    jid = Journal(s.db, "paper").add(p.get("symbol"), p.get("why") or "", setup=p.get("setup") or None,
                                     mistakes=p.get("mistakes") or None, rating=rating)
    return {"message": f"Journal note #{jid} saved", "refresh": ["journal", "journal_stats"]}


@action("journal_review_form")
def act_journal_review_form(s, p):
    return {"open": {"panel": "journal", "params": {"review": p["id"]}}, "message": f"Reviewing entry #{p['id']}"}


@action("journal_update")
def act_journal_update(s, p):
    rating = int(p["rating"]) if str(p.get("rating") or "").strip() else None
    Journal(s.db, "paper").update(int(p["id"]), setup=p.get("setup") or None, mistakes=p.get("mistakes") or None,
                                  rating=rating, review=p.get("review") or None)
    return {"message": f"Entry #{p['id']} updated", "refresh": ["journal", "journal_stats"]}


@action("replay_start")
def act_replay_start(s, p):
    from ..replay import ReplaySession
    syms = [x.strip().upper() for x in str(p.get("symbols") or "SPY").replace(",", " ").split() if x.strip()]
    s.replay = ReplaySession(s.db, s.provider, p.get("day"), syms, interval=p.get("interval") or "5m",
                             costs=s.costs, bus=s.bus)
    return {"message": f"Replay of {p.get('day')} started ({', '.join(syms)})", "refresh": ["replay"]}


@action("replay_step")
def act_replay_step(s, p):
    if not s.replay:
        raise OrderError("start a replay session first")
    n = int(p.get("n") or 1)
    if p.get("minutes"):
        from ..marketdata.base import INTERVAL_SECONDS
        n = max(1, int(int(p["minutes"]) * 60 / INTERVAL_SECONDS.get(s.replay.interval, 300)))
    st = s.replay.step(n)
    return {"message": f"Replay clock {st['clock']} ET", "refresh": ["replay"], "quiet": True,
            "stop_autoplay": st["finished"]}


@action("replay_stop")
def act_replay_stop(s, p):
    s.replay = None
    return {"message": "Replay session ended", "refresh": ["replay"]}
