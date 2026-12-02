"""System panels: help, data quality dashboard, watchlist, settings, plugins."""
from __future__ import annotations

from .. import view as v
from ..config import PLACEHOLDER_UA
from ..plugins import ACTIONS, PANELS, action, panel
from ..util import iso, market_status


@panel("help", "Help", commands=["HELP", "H", "?", "COMMANDS"], size="l", category="System",
       help="All commands and keyboard shortcuts")
def help_panel(ctx):
    cats: dict[str, list] = {}
    for p in PANELS.values():
        cats.setdefault(p.category, []).append(p)
    blocks = [v.text(
        "Type a ticker and press Enter to link every panel to it (e.g. AAPL <GO>). Then add a function: "
        "AAPL GP, AAPL INSIDERS, SPY REPORT, COMP AAPL MSFT, BUY 10 AAPL, SELL 5 AAPL LMT 250, SCREEN 3+ insider buys "
        "in 30 days, market cap over $1B.\n"
        "Keys: / or Ctrl+K focus the command line · Enter = GO · ↑/↓ history · Tab completes · Esc leaves the command "
        "line · Alt+1…9 focus a panel · Alt+W close focused panel · Alt+R refresh it · Alt+L toggle its link · "
        "Alt+S save layout · Alt+[ / ] switch layouts.", cls="muted")]
    order = ["Trading", "Insiders", "Research", "Markets", "Analysis", "Reports", "Macro", "System", "General", "Plugins"]
    for cat in sorted(cats, key=lambda c: order.index(c) if c in order else 99):
        rows = [{"commands": " · ".join(p.commands), "panel": p.title, "ticker": "yes" if p.needs_ticker else "",
                 "help": p.help + (f"  [{p.args_help}]" if p.args_help else "")}
                for p in sorted(cats[cat], key=lambda p: p.title)]
        blocks.append(v.table(rows, [("commands", "Command", "text"), ("panel", "Panel", "text"),
                                     ("ticker", "Needs ticker", "text"), ("help", "What it does", "text")], title=cat))
    blocks.append(v.table([{"command": "BUY / SELL", "syntax": "BUY 100 AAPL [MKT | LMT 180 | STP 170 | STPLMT 170 169] [GTC] [why …]"},
                           {"command": "CANCEL", "syntax": "CANCEL <order id>"},
                           {"command": "WATCH", "syntax": "WATCH ADD NVDA · WATCH DEL NVDA"},
                           {"command": "LAYOUT", "syntax": "LAYOUT SAVE name · LAYOUT LOAD name · LAYOUT DEL name"},
                           {"command": "RESET", "syntax": "RESET PAPER 100000  (wipes the paper account)"}],
                          title="Action commands"))
    return v.view("SN Desk - Help", *blocks)


@panel("data_quality", "Data Quality", commands=["DQ", "FEEDS", "STATUS"], refresh=30, size="l", category="System",
       help="How fresh each data feed is")
def data_quality(ctx):
    rows = ctx.s.feeds.status()
    for r in rows:
        age = r["age_seconds"]
        r["age"] = "never" if age is None else (f"{age / 60:.0f} min" if age < 7200 else f"{age / 3600:.1f} h")
        r["expected"] = f"{r['expected_seconds'] / 60:.0f} min" if r["expected_seconds"] else "on demand"
    counts = {k: sum(1 for r in rows if r["state"] == k) for k in ("fresh", "degraded", "stale", "error")}
    jobs = []
    if ctx.s.scheduler:
        for j in ctx.s.scheduler.get_jobs():
            jobs.append({"job": j.id, "next_run": j.next_run_time.isoformat() if j.next_run_time else None})
    return v.view("Data Quality",
                  v.kv([("Fresh", counts["fresh"]), ("Degraded", counts["degraded"]), ("Stale", counts["stale"]),
                        ("Error", counts["error"]), ("Market data", ctx.s.md.name), ("US market", market_status()),
                        ("SEC configured", ctx.s.cfg.sec_user_agent_ok), ("Scheduler", "running" if ctx.s.scheduler else "off")],
                       cols=4),
                  v.table(rows, [("feed", "Feed", "text"), ("state", "State", "status"), ("age", "Last OK", "text"),
                                 ("expected", "Expected every", "text"), ("ok_count", "OK", "int"), ("err_count", "Errors", "int"),
                                 ("last_error", "Last error", "text")], empty="No feed has been used yet."),
                  v.table(jobs, title="Scheduled jobs") if jobs else None)


@panel("watchlist", "Watchlist", commands=["WL", "WATCHLIST", "W"], refresh=30, size="m", category="System")
def watchlist(ctx):
    syms = ctx.s.watchlist()
    qs = ctx.s.md.get_quotes(syms) if syms else {}
    rows = [{"symbol": s, "last": qs[s].last if s in qs else None, "change_pct": qs[s].change_pct if s in qs else None,
             "_actions": [{"label": "✕", "action": "watch_remove", "payload": {"symbol": s}}]} for s in syms]
    return v.view("Watchlist", v.form("watch_add", [{"name": "symbol", "label": "Add", "type": "text",
                                                      "placeholder": "TSLA"}], submit="Add", inline=True),
                  v.table(rows, [("symbol", "Symbol", "ticker"), ("last", "Last", "num"), ("change_pct", "Chg", "chg")]),
                  source=ctx.s.md.name)


@action("watch_add")
def act_watch_add(s, p):
    sym = (p.get("symbol") or "").strip().upper()
    if not sym:
        raise ValueError("symbol required")
    s.db.execute("INSERT OR IGNORE INTO watchlist(symbol, added_at) VALUES(?,?)", (sym, iso()))
    return {"message": f"{sym} added to watchlist", "refresh": ["watchlist"]}


@action("watch_remove")
def act_watch_remove(s, p):
    s.db.execute("DELETE FROM watchlist WHERE symbol=?", (p["symbol"].upper(),))
    return {"message": f"{p['symbol']} removed", "refresh": ["watchlist"]}


@panel("settings", "Settings", commands=["SETTINGS", "CONFIG", "KEYS", "PDFU"], size="m", category="System",
       help="Which data sources and keys are configured")
def settings(ctx):
    c = ctx.s.cfg
    keys = [{"key": k, "configured": bool(val)} for k, val in c.section("keys").items()]
    return v.view("Settings",
                  v.kv([("Config file", str(c.path) if c.path else "config.toml not found (using defaults)"),
                        ("Market data provider", c.get("market_data.provider")),
                        ("SEC user agent", "OK" if c.sec_user_agent_ok else f"NOT SET (still contains {PLACEHOLDER_UA})"),
                        ("Starting cash", c.get("paper.starting_cash")), ("Timezone", c.get("app.timezone")),
                        ("AI model", c.get("ai.model")), ("Data folder", str(c.data_dir))], fmts={"Starting cash": "money"},
                       cols=1),
                  v.table(keys, [("key", "API key", "text"), ("configured", "Configured", "bool")]),
                  v.text("Edit config.toml (next to SNDesk.py) and restart to change settings. Keys never leave your "
                         "computer except in requests to their own provider.", cls="muted"),
                  v.buttons([{"label": "Reset paper account", "action": "account_reset", "payload": {},
                              "confirm": "Delete all paper orders, fills, positions and journal entries?"}]))


@panel("plugins", "Plugins", commands=["PLUGINS", "PANELS"], size="m", category="System",
       help="Every registered panel and action (built-in and from the plugins/ folder)")
def plugins_panel(ctx):
    rows = [{"id": p.id, "title": p.title, "category": p.category, "commands": ", ".join(p.commands),
             "module": p.func.__module__} for p in PANELS.values()]
    return v.view("Plugins & Panels", v.text("Add a .py file to the plugins/ folder with an @panel function to create "
                                             "a new panel - see plugins/example_plugin.py.", cls="muted"),
                  v.table(rows), v.text("Actions: " + ", ".join(sorted(ACTIONS)), cls="muted small"))
