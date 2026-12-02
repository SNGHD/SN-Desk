"""Company research data: profile/key stats, analyst ratings, fundamentals, calendars,
market overview, comparison and peers. Yahoo (yfinance) by default; Finnhub/FMP
are used automatically when keys are present."""
from __future__ import annotations

import logging
import threading
import time
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from ..universe import SP100

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
_memo: dict[tuple, tuple[float, Any]] = {}
_memo_lock = threading.Lock()


def memo(key: tuple, ttl: float, fn):
    with _memo_lock:
        hit = _memo.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    with _memo_lock:
        _memo[key] = (time.time(), val)
    return val


def _yf():
    import yfinance as yf
    return yf


# ----------------------------------------------------------------- profile
def info(symbol: str) -> dict:
    def load():
        try:
            return _yf().Ticker(symbol).info or {}
        except Exception as exc:
            log.info("yahoo info failed for %s: %s", symbol, exc)
            return {}
    return memo(("info", symbol.upper()), 3600, load)


def dividend_yield(i: dict) -> float | None:
    dy = i.get("dividendYield")
    if dy is None:
        dy = i.get("trailingAnnualDividendYield")
        return dy
    return dy / 100 if dy > 0.3 else dy  # Yahoo switched this field to percent units


def key_stats(s: "Services", symbol: str) -> dict:
    i = info(symbol)
    q = None
    try:
        q = s.md.get_quote(symbol)
    except Exception:
        pass
    return {
        "Name": i.get("longName") or i.get("shortName") or symbol.upper(),
        "Type": i.get("quoteType"),
        "Exchange": i.get("fullExchangeName") or i.get("exchange"),
        "Sector": i.get("sector") or i.get("category"),
        "Industry": i.get("industry"),
        "Price": q.last if q else i.get("currentPrice") or i.get("regularMarketPrice"),
        "Change": q.change_pct if q else None,
        "Currency": i.get("currency"),
        "Market cap": i.get("marketCap") or i.get("totalAssets"),
        "Enterprise value": i.get("enterpriseValue"),
        "P/E (ttm)": i.get("trailingPE"),
        "P/E (fwd)": i.get("forwardPE"),
        "PEG": i.get("trailingPegRatio") or i.get("pegRatio"),
        "P/S": i.get("priceToSalesTrailing12Months"),
        "P/B": i.get("priceToBook"),
        "EV/EBITDA": i.get("enterpriseToEbitda"),
        "Div yield": dividend_yield(i),
        "Beta": i.get("beta") or i.get("beta3Year"),
        "52w high": i.get("fiftyTwoWeekHigh"),
        "52w low": i.get("fiftyTwoWeekLow"),
        "Avg volume": i.get("averageVolume"),
        "Shares out": i.get("sharesOutstanding"),
        "Float": i.get("floatShares"),
        "Gross margin": i.get("grossMargins"),
        "Op margin": i.get("operatingMargins"),
        "Net margin": i.get("profitMargins"),
        "ROE": i.get("returnOnEquity"),
        "Rev growth": i.get("revenueGrowth"),
        "EPS growth": i.get("earningsGrowth"),
        "Debt/Equity": (i.get("debtToEquity") or 0) / 100 if i.get("debtToEquity") else None,
        "Free cash flow": i.get("freeCashflow"),
        "Employees": i.get("fullTimeEmployees"),
        "Expense ratio": i.get("netExpenseRatio") or i.get("annualReportExpenseRatio"),
        "Target (mean)": i.get("targetMeanPrice"),
        "Rating": (i.get("recommendationKey") or "").replace("_", " ").title() or None,
        "Analysts": i.get("numberOfAnalystOpinions"),
    }


STAT_FMTS = {"Price": "num", "Change": "chg", "Market cap": "big", "Enterprise value": "big", "Div yield": "pct",
             "Avg volume": "big", "Shares out": "big", "Float": "big", "Gross margin": "pct", "Op margin": "pct",
             "Net margin": "pct", "ROE": "pct", "Rev growth": "pct", "EPS growth": "pct", "Free cash flow": "big",
             "Employees": "int", "Expense ratio": "pct", "Analysts": "int"}


def description(symbol: str) -> str:
    return info(symbol).get("longBusinessSummary") or ""


def etf_holdings(symbol: str) -> pd.DataFrame:
    try:
        fd = _yf().Ticker(symbol).funds_data
        th = fd.top_holdings
        if th is None or th.empty:
            return pd.DataFrame()
        df = th.reset_index()
        df.columns = [str(c).lower().replace(" ", "_") for c in df.columns]
        return df
    except Exception:
        return pd.DataFrame()


# ---------------------------------------------------------------- analysts
CONSENSUS = [(1.5, "Strong Buy"), (2.5, "Buy"), (3.5, "Hold"), (4.5, "Sell"), (9, "Strong Sell")]


def _consensus(row: pd.Series) -> tuple[float | None, str | None]:
    w = {"strongBuy": 1, "buy": 2, "hold": 3, "sell": 4, "strongSell": 5}
    n = sum(float(row.get(k, 0) or 0) for k in w)
    if not n:
        return None, None
    score = sum(float(row.get(k, 0) or 0) * v for k, v in w.items()) / n
    return score, next(label for lim, label in CONSENSUS if score < lim)


def analysts(s: "Services", symbol: str) -> dict:
    out: dict[str, Any] = {"trend": pd.DataFrame(), "changes": pd.DataFrame(), "targets": {}, "consensus": {}}
    t = _yf().Ticker(symbol)
    try:
        rec = t.recommendations
        if rec is not None and not rec.empty:
            out["trend"] = rec.copy()
    except Exception:
        pass
    if out["trend"].empty and s.finnhub.enabled:
        try:
            fr = pd.DataFrame(s.finnhub.recommendations(symbol)).head(4)
            if not fr.empty:
                out["trend"] = fr.rename(columns={"strongBuy": "strongBuy", "strongSell": "strongSell"})
        except Exception:
            pass
    tr = out["trend"]
    if not tr.empty:
        rows = []
        for _, r in tr.iterrows():
            score, label = _consensus(r)
            rows.append({"period": r.get("period"), "strong_buy": r.get("strongBuy"), "buy": r.get("buy"),
                         "hold": r.get("hold"), "sell": r.get("sell"), "strong_sell": r.get("strongSell"),
                         "score": score, "consensus": label})
        out["trend"] = pd.DataFrame(rows)
        scores = out["trend"]["score"].tolist()
        out["consensus"] = {"current": out["trend"]["consensus"].iloc[0], "score": scores[0],
                            "change_1m": (scores[0] - scores[1]) if len(scores) > 1 and scores[1] else None,
                            "change_3m": (scores[0] - scores[-1]) if len(scores) > 3 and scores[-1] else None}
    try:
        ud = t.upgrades_downgrades
        if ud is not None and not ud.empty:
            ud = ud.reset_index().head(60)
            ud.columns = [c[0].lower() + c[1:] for c in ud.columns]
            out["changes"] = ud.rename(columns={"gradeDate": "date", "toGrade": "to_grade", "fromGrade": "from_grade",
                                                "priceTargetAction": "pt_action", "currentPriceTarget": "price_target",
                                                "priorPriceTarget": "prior_target"})
    except Exception:
        pass
    try:
        pt = t.analyst_price_targets or {}
        out["targets"] = {k: pt.get(k) for k in ("current", "low", "mean", "median", "high")}
    except Exception:
        pass
    if s.fmp.enabled:
        try:
            c = s.fmp.price_target_consensus(symbol)
            out["targets"].update({"fmp_consensus": c.get("targetConsensus"), "fmp_high": c.get("targetHigh"),
                                   "fmp_low": c.get("targetLow")})
        except Exception:
            pass
    return out


# ------------------------------------------------------------ fundamentals
STATEMENT_ROWS = {
    "income": ["Total Revenue", "Cost Of Revenue", "Gross Profit", "Research And Development",
               "Selling General And Administration", "Operating Income", "EBITDA", "Interest Expense",
               "Pretax Income", "Tax Provision", "Net Income", "Diluted EPS", "Diluted Average Shares"],
    "balance": ["Cash And Cash Equivalents", "Other Short Term Investments", "Receivables", "Inventory",
                "Current Assets", "Total Assets", "Accounts Payable", "Current Liabilities", "Total Debt",
                "Net Debt", "Total Liabilities Net Minority Interest", "Stockholders Equity",
                "Retained Earnings", "Ordinary Shares Number"],
    "cashflow": ["Operating Cash Flow", "Capital Expenditure", "Free Cash Flow", "Depreciation And Amortization",
                 "Stock Based Compensation", "Repurchase Of Capital Stock", "Cash Dividends Paid",
                 "Issuance Of Debt", "Repayment Of Debt", "Investing Cash Flow", "Financing Cash Flow"],
}


def statements(symbol: str, quarterly: bool = False) -> dict[str, pd.DataFrame]:
    def load():
        t = _yf().Ticker(symbol)
        raw = {
            "income": t.quarterly_income_stmt if quarterly else t.income_stmt,
            "balance": t.quarterly_balance_sheet if quarterly else t.balance_sheet,
            "cashflow": t.quarterly_cashflow if quarterly else t.cashflow,
        }
        out = {}
        for k, df in raw.items():
            if df is None or df.empty:
                out[k] = pd.DataFrame()
                continue
            rows = [r for r in STATEMENT_ROWS[k] if r in df.index]
            df = df.loc[rows] if rows else df
            df.columns = [pd.Timestamp(c).date().isoformat() for c in df.columns]
            out[k] = df.iloc[:, :5]
        return out
    return memo(("stmts", symbol.upper(), quarterly), 6 * 3600, load)


def ratios(stmts: dict[str, pd.DataFrame]) -> pd.DataFrame:
    inc, bal, cf = stmts.get("income"), stmts.get("balance"), stmts.get("cashflow")
    if inc is None or inc.empty:
        return pd.DataFrame()

    def g(df, row):
        return df.loc[row] if df is not None and not df.empty and row in df.index else pd.Series(dtype=float)

    rev = g(inc, "Total Revenue")
    out = {
        "Gross margin": g(inc, "Gross Profit") / rev,
        "Operating margin": g(inc, "Operating Income") / rev,
        "Net margin": g(inc, "Net Income") / rev,
        "Revenue growth": rev / rev.shift(-1) - 1,
        "ROE": g(inc, "Net Income") / g(bal, "Stockholders Equity"),
        "ROA": g(inc, "Net Income") / g(bal, "Total Assets"),
        "Debt / Equity": g(bal, "Total Debt") / g(bal, "Stockholders Equity"),
        "Current ratio": g(bal, "Current Assets") / g(bal, "Current Liabilities"),
        "FCF margin": g(cf, "Free Cash Flow") / rev,
        "Capex / Revenue": -g(cf, "Capital Expenditure") / rev,
        "Interest coverage": g(inc, "Operating Income") / g(inc, "Interest Expense").abs(),
    }
    df = pd.DataFrame(out).T
    return df.replace([np.inf, -np.inf], np.nan)


# --------------------------------------------------------------- calendars
def earnings_calendar(s: "Services", symbols: list[str], days: int = 21) -> pd.DataFrame:
    rows = []
    if s.finnhub.enabled:
        try:
            for e in s.finnhub.earnings_calendar(days):
                rows.append({"date": e.get("date"), "ticker": e.get("symbol"), "time": e.get("hour"),
                             "eps_est": e.get("epsEstimate"), "eps_actual": e.get("epsActual"),
                             "rev_est": e.get("revenueEstimate"), "source": "finnhub"})
        except Exception as exc:
            log.info("finnhub earnings calendar failed: %s", exc)
    have = {r["ticker"] for r in rows}
    for sym in symbols:
        if sym in have:
            continue
        try:
            cal = memo(("cal", sym), 6 * 3600, lambda sym=sym: _yf().Ticker(sym).calendar)
        except Exception:
            continue
        if not isinstance(cal, dict):
            continue
        dates = cal.get("Earnings Date") or []
        for d in dates[:1]:
            rows.append({"date": str(d), "ticker": sym, "time": None, "eps_est": cal.get("Earnings Average"),
                         "eps_actual": None, "rev_est": cal.get("Revenue Average"), "source": "demo" if s.demo else "yahoo"})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["date"] = pd.to_datetime(df["date"], errors="coerce")
    today = pd.Timestamp(date.today())
    df = df[(df["date"] >= today - pd.Timedelta(days=1)) & (df["date"] <= today + pd.Timedelta(days=days))]
    if have:  # with Finnhub the full market is listed: keep watchlist names first
        df["watch"] = df["ticker"].isin(symbols)
        df = df.sort_values(["watch", "date"], ascending=[False, True]).drop(columns="watch")
    else:
        df = df.sort_values("date")
    df["date"] = df["date"].dt.date.astype(str)
    return df


def economic_calendar(s: "Services", days: int = 14) -> pd.DataFrame:
    rows = []
    try:
        rows = s.fred.release_calendar(days)
    except Exception as exc:
        log.info("FRED release calendar unavailable: %s", exc)
    if not rows and s.finnhub.enabled:
        try:
            for e in s.finnhub.economic_calendar():
                rows.append({"date": e.get("time", "")[:10], "release": e.get("event"), "country": e.get("country"),
                             "estimate": e.get("estimate"), "prior": e.get("prev"), "impact": e.get("impact")})
        except Exception:
            pass
    return pd.DataFrame(rows)


# ---------------------------------------------------------- market overview
def quotes_table(s: "Services", mapping: dict[str, str]) -> pd.DataFrame:
    qs = s.md.get_quotes(list(mapping))
    rows = []
    for sym, name in mapping.items():
        q = qs.get(sym.upper())
        rows.append({"symbol": sym, "name": name, "last": q.last if q else None,
                     "change": q.change if q else None, "change_pct": q.change_pct if q else None})
    return pd.DataFrame(rows)


def movers(s: "Services", kind: str = "day_gainers", count: int = 15) -> pd.DataFrame:
    try:
        res = memo(("screen", kind), 300, lambda: _yf().screen(kind, count=count))
        quotes = res.get("quotes", []) if isinstance(res, dict) else []
        if quotes:
            return pd.DataFrame([{"ticker": q.get("symbol"), "name": q.get("shortName"),
                                  "last": q.get("regularMarketPrice"),
                                  "change_pct": (q.get("regularMarketChangePercent") or 0) / 100,
                                  "volume": q.get("regularMarketVolume"), "market_cap": q.get("marketCap")}
                                 for q in quotes])
    except Exception as exc:
        log.info("yahoo screen unavailable (%s); using S&P 100 fallback", exc)
    qs = s.md.get_quotes(SP100)
    df = pd.DataFrame([{"ticker": k, "name": "", "last": q.last, "change_pct": q.change_pct, "volume": q.volume,
                        "market_cap": None} for k, q in qs.items() if q.change_pct is not None])
    if df.empty:
        return df
    if kind == "most_actives":
        return df.sort_values("volume", ascending=False).head(count)
    return df.sort_values("change_pct", ascending=kind == "day_losers").head(count)


# ------------------------------------------------------------- comparison
def compare(s: "Services", symbols: list[str], period: str = "1y") -> dict:
    px = s.md.get_closes(symbols, period=period, field_name="adj_close")
    if px.empty:
        return {"rebased": px, "corr": px, "table": pd.DataFrame()}
    px = px.ffill().dropna(how="all")
    rebased = px / px.bfill().iloc[0] * 100
    rets = px.pct_change(fill_method=None).dropna(how="all")
    corr = rets.corr()
    rows = []
    for sym in px.columns:
        i = info(sym)
        r = rets[sym].dropna()
        rows.append({"ticker": sym, "return": float(px[sym].dropna().iloc[-1] / px[sym].dropna().iloc[0] - 1),
                     "volatility": float(r.std() * np.sqrt(252)) if len(r) > 2 else None,
                     "market_cap": i.get("marketCap"), "pe": i.get("trailingPE"), "fwd_pe": i.get("forwardPE"),
                     "ps": i.get("priceToSalesTrailing12Months"), "pb": i.get("priceToBook"),
                     "ev_ebitda": i.get("enterpriseToEbitda"), "net_margin": i.get("profitMargins"),
                     "roe": i.get("returnOnEquity"), "rev_growth": i.get("revenueGrowth"),
                     "div_yield": dividend_yield(i), "beta": i.get("beta")})
    return {"rebased": rebased, "corr": corr, "table": pd.DataFrame(rows)}


# ------------------------------------------------------------------- peers
def peers(s: "Services", symbol: str, limit: int = 10) -> list[str]:
    symbol = symbol.upper()
    if s.finnhub.enabled:
        try:
            p = [x for x in s.finnhub.peers(symbol) if x and x.upper() != symbol]
            if p:
                return p[:limit]
        except Exception:
            pass
    ind = info(symbol).get("industry")
    sec = info(symbol).get("sector")
    if not ind:
        return []
    rows = s.db.query("SELECT ticker, data FROM screener_metrics")
    import json
    same_ind, same_sec = [], []
    for r in rows:
        d = json.loads(r["data"])
        if r["ticker"] == symbol:
            continue
        if d.get("industry") == ind:
            same_ind.append((d.get("market_cap") or 0, r["ticker"]))
        elif d.get("sector") == sec:
            same_sec.append((d.get("market_cap") or 0, r["ticker"]))
    ranked = [t for _, t in sorted(same_ind, reverse=True)] + [t for _, t in sorted(same_sec, reverse=True)]
    return ranked[:limit]


def upcoming(days: int) -> tuple[date, date]:
    return date.today(), date.today() + timedelta(days=days)
