"""Scheduled morning brief: watchlist moves, overnight news, insider moves, macro and earnings."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING

import pandas as pd

from ..alerts import notify
from ..analytics import insiders as ins
from ..sources import news as newsmod
from ..sources import research
from .report import env

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
MACRO = {"ES=F": "S&P futures", "NQ=F": "Nasdaq futures", "^VIX": "VIX", "^TNX": "US 10Y yield",
         "DX-Y.NYB": "Dollar index", "USDNOK=X": "USD/NOK", "BZ=F": "Brent", "GC=F": "Gold", "BTC-USD": "Bitcoin"}


def build(s: "Services") -> dict:
    wl = s.watchlist()
    errors = {}
    try:
        moves = research.quotes_table(s, {t: t for t in wl}).sort_values("change_pct", ascending=False)
    except Exception as exc:
        moves, errors["watchlist"] = pd.DataFrame(), str(exc)
    try:
        macro = research.quotes_table(s, MACRO)
    except Exception as exc:
        macro, errors["macro"] = pd.DataFrame(), str(exc)
    for t in wl:
        try:
            newsmod.refresh(s, t)
        except Exception as exc:
            errors[f"news {t}"] = str(exc)
    news = newsmod.latest(s, None, hours=18, limit=200)
    if not news.empty:
        news = news[news["ticker"].isin(wl)].head(25)
    if s.cfg.sec_user_agent_ok:
        try:
            s.edgar.ingest_current_form4(100)
        except Exception as exc:
            errors["form4"] = str(exc)
    insider = ins.load_transactions(s.db, days=4, by="filed_at")
    wl_insider = insider[insider["ticker"].isin(wl)] if not insider.empty else insider
    big_buys = insider[(insider["code"] == "P")].sort_values("value", ascending=False).head(10) if not insider.empty else insider
    clusters = ins.cluster_buys(s.db, days=14)
    try:
        earnings = research.earnings_calendar(s, wl, days=7)
        if not earnings.empty:
            earnings = earnings[earnings["ticker"].isin(wl)]
    except Exception as exc:
        earnings, errors["earnings"] = pd.DataFrame(), str(exc)
    bal = s.broker.get_balance().as_dict()
    return {"date": datetime.now().strftime("%A %d %B %Y"), "moves": moves.to_dict("records"),
            "macro": macro.to_dict("records"), "news": news.to_dict("records") if not news.empty else [],
            "wl_insider": wl_insider.head(20).to_dict("records") if not wl_insider.empty else [],
            "big_buys": big_buys.to_dict("records") if not big_buys.empty else [],
            "clusters": clusters.head(8).to_dict("records") if not clusters.empty else [],
            "earnings": earnings.to_dict("records") if not earnings.empty else [], "balance": bal, "errors": errors}


def text_summary(ctx: dict) -> str:
    lines = [f"Morning brief {ctx['date']}"]
    if ctx["macro"]:
        lines.append("Macro: " + ", ".join(f"{m['name']} {m['change_pct'] * 100:+.1f}%" for m in ctx["macro"]
                                          if m.get("change_pct") is not None)[:600])
    if ctx["moves"]:
        lines.append("Watchlist: " + ", ".join(f"{m['symbol']} {m['change_pct'] * 100:+.1f}%" for m in ctx["moves"]
                                              if m.get("change_pct") is not None))
    for n in ctx["news"][:6]:
        lines.append(f"• {n['ticker']}: {n['headline']}")
    for r in ctx["wl_insider"][:5]:
        lines.append(f"Insider {r['ticker']}: {r['owner_name']} {r['side']} ${r['value'] or 0:,.0f}")
    for c in ctx["clusters"][:3]:
        lines.append(f"Cluster buy {c['ticker']}: {c['insiders']} insiders ${c['total_value']:,.0f}")
    lines.append(f"Paper equity ${ctx['balance']['equity']:,.0f} ({ctx['balance']['total_return'] * 100:+.2f}%)")
    return "\n".join(lines)


def run(s: "Services", send: bool = True) -> dict:
    ctx = build(s)
    html = env.get_template("brief.html").render(**ctx)
    path = s.reports_dir / f"morning_brief_{datetime.now():%Y%m%d}.html"
    path.write_text(html, encoding="utf-8")
    result = {"html": path, "sent": None}
    if send:
        channels = notify.configured_channels(s)
        result["sent"] = notify.send(s, text_summary(ctx), channels, subject=f"SN Desk morning brief {ctx['date']}",
                                     html=html)
    return result
