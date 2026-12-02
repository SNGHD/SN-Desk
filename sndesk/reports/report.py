"""One-click stock / ETF report exported as HTML and PDF.

Contents: price chart, key stats, insider activity, analyst ratings, news and a
risk summary (plus top holdings for ETFs). Every section degrades gracefully
when its source is unavailable.
"""
from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pandas as pd
from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..analytics import insiders as ins
from ..analytics import risk
from ..sources import news as newsmod
from ..sources import research
from . import charts

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
TEMPLATES = Path(__file__).parent / "templates"
env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["html"]))


def fmt(v, kind: str = "num") -> str:
    if v is None or (isinstance(v, float) and v != v):
        return "–"
    try:
        if kind == "pct":
            return f"{v * 100:.1f}%"
        if kind == "chg":
            return f"{v * 100:+.2f}%"
        if kind == "big":
            a = abs(v)
            for div, suf in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
                if a >= div:
                    return f"{v / div:.2f}{suf}"
            return f"{v:,.0f}"
        if kind == "money":
            return f"${v:,.0f}"
        if kind == "int":
            return f"{v:,.0f}"
        if isinstance(v, (int, float)):
            return f"{v:,.2f}"
    except (TypeError, ValueError):
        pass
    return str(v)


env.filters["fmt"] = fmt


def _safe(label: str, errors: dict, fn, default=None):
    try:
        return fn()
    except Exception as exc:
        errors[label] = str(exc)[:200]
        log.info("report section %s failed: %s", label, exc)
        return default


def build_context(s: "Services", ticker: str) -> dict:
    t = ticker.upper()
    errors: dict[str, str] = {}
    stats = _safe("key stats", errors, lambda: research.key_stats(s, t), {})
    bars = _safe("prices", errors, lambda: s.md.get_bars(t, period="1y"), pd.DataFrame())
    bench = _safe("benchmark", errors, lambda: s.md.get_bars(s.cfg.get("app.benchmark", "SPY"), period="1y"),
                  pd.DataFrame())
    long_bars = _safe("prices 3y", errors, lambda: s.md.get_bars(t, period="3y"), pd.DataFrame())
    risk_sum = {}
    if not long_bars.empty:
        b = bench["close"] if not bench.empty else None
        if b is not None:
            b = _safe("benchmark 3y", errors, lambda: s.md.get_bars(s.cfg.get("app.benchmark", "SPY"), period="3y")["close"], b)
        risk_sum = risk.summary(long_bars["close"], b, rf=float(s.cfg.get("app.risk_free_rate", 0.04)))
    if s.cfg.sec_user_agent_ok and stats.get("Type") != "ETF":
        _safe("insider download", errors, lambda: s.edgar.form4_for_ticker(t, limit=40))
    net = _safe("insider activity", errors, lambda: ins.net_activity(s.db, t), [])
    insider_rows = _safe("insider table", errors, lambda: ins.load_transactions(s.db, t, days=180).head(15),
                         pd.DataFrame())
    clusters = _safe("cluster buys", errors, lambda: ins.cluster_buys(s.db, days=180, ticker=t), pd.DataFrame())
    analyst = _safe("analyst ratings", errors, lambda: research.analysts(s, t), {})
    _safe("news refresh", errors, lambda: newsmod.refresh(s, t))
    news_df = _safe("news", errors, lambda: newsmod.latest(s, t, limit=12), pd.DataFrame())
    holdings = research.etf_holdings(t) if stats.get("Type") == "ETF" else pd.DataFrame()
    events = _safe("8-K events", errors, lambda: s.edgar.events_8k(t, limit=8), []) if s.cfg.sec_user_agent_ok else []
    chart = charts.price_chart(bars, f"{t} - 1 year") if not bars.empty else None
    rel = None
    if not bars.empty and not bench.empty:
        a = bars["close"] / bars["close"].iloc[0] - 1
        b = bench["close"] / bench["close"].iloc[0] - 1
        rel = charts.line_chart({t: a, s.cfg.get("app.benchmark", "SPY"): b}, "Relative performance (1y)", pct=True)
    risk_flags = []
    if risk_sum.get("volatility") and risk_sum["volatility"] > 0.45:
        risk_flags.append(f"High volatility ({risk_sum['volatility'] * 100:.0f}% annualised)")
    if risk_sum.get("max_drawdown") and risk_sum["max_drawdown"] < -0.4:
        risk_flags.append(f"Deep drawdown history ({risk_sum['max_drawdown'] * 100:.0f}% max)")
    if net and net[-1]["net_value"] < -5e6:
        risk_flags.append("Heavy net insider selling over 90 days")
    if (stats.get("Debt/Equity") or 0) > 2:
        risk_flags.append(f"High leverage (debt/equity {stats['Debt/Equity']:.1f}x)")
    cons = (analyst or {}).get("consensus") or {}
    if cons.get("change_3m") and cons["change_3m"] > 0.2:
        risk_flags.append("Analyst consensus has deteriorated over 3 months")
    return {
        "ticker": t, "generated": datetime.now().strftime("%Y-%m-%d %H:%M"), "stats": stats,
        "stat_items": [(k, val) for k, val in stats.items() if k != "Name" and val not in (None, "")],
        "subtitle": " · ".join(str(x) for x in (stats.get("Type"), stats.get("Exchange"),
                                                " / ".join(str(y) for y in (stats.get("Sector"), stats.get("Industry")) if y))
                               if x),
        "stat_fmts": research.STAT_FMTS, "description": research.description(t)[:1500], "chart": chart,
        "rel_chart": rel, "risk": risk_sum, "risk_flags": risk_flags, "net": net,
        "insiders": insider_rows.to_dict("records") if isinstance(insider_rows, pd.DataFrame) else [],
        "clusters": clusters.to_dict("records") if isinstance(clusters, pd.DataFrame) else [],
        "analyst": analyst or {}, "analyst_changes": (analyst or {}).get("changes", pd.DataFrame()).head(10).to_dict("records")
        if isinstance((analyst or {}).get("changes"), pd.DataFrame) else [],
        "news": news_df.to_dict("records") if isinstance(news_df, pd.DataFrame) else [],
        "holdings": holdings.head(15).to_dict("records"), "events": events, "errors": errors,
        "provider": s.md.name, "demo": bool(getattr(s, "demo", False)),
    }


def generate(s: "Services", ticker: str, pdf: bool = True) -> dict:
    ctx = build_context(s, ticker)
    html = env.get_template("report.html").render(**ctx)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    base = s.reports_dir / f"{ctx['ticker'].replace('^', '')}_{stamp}"
    html_path = base.with_suffix(".html")
    html_path.write_text(html, encoding="utf-8")
    out = {"html": html_path, "pdf": None, "errors": ctx["errors"], "ticker": ctx["ticker"]}
    if pdf:
        out["pdf"] = to_pdf(html, base.with_suffix(".pdf"))
    return out


def to_pdf(html: str, path: Path) -> Path | None:
    try:
        from xhtml2pdf import pisa
    except Exception as exc:  # pragma: no cover - optional dependency
        log.warning("PDF export unavailable (%s). Install xhtml2pdf.", exc)
        return None
    # xhtml2pdf drops images sized with CSS percentages: give them a fixed width instead
    html = html.replace("img { width: 100%; }", "").replace("<img src=", '<img width="500" src=')
    with open(path, "wb") as fh:
        res = pisa.CreatePDF(html, dest=fh, encoding="utf-8")
    if res.err:
        log.warning("PDF export had %s errors", res.err)
    return path
