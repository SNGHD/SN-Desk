"""A stand-in for the ``yfinance`` module, used only in demo mode.

It answers every question from the invented universe in ``universe.py`` and never touches the network.
``install()`` registers this module as ``sys.modules["yfinance"]``, so the rest of SN Desk (which does
``import yfinance``) transparently talks to it.
"""
from __future__ import annotations

import math
import sys
import zlib
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd

from . import universe as U

_MD = None  # the demo market data (set by install)
__version__ = "demo"


def install(md) -> None:
    global _MD
    _MD = md
    sys.modules["yfinance"] = sys.modules[__name__]


def _rng(symbol: str, tag: str) -> np.random.RandomState:
    return np.random.RandomState(zlib.crc32(f"{symbol}|{tag}".encode()) & 0x7FFFFFFF)


def _last(symbol: str) -> float:
    return float(_MD.get_quote(symbol).last)


# ------------------------------------------------------------------------------------------ statements
def _statements(co: U.Company, quarterly: bool) -> dict[str, pd.DataFrame]:
    price = _last(co.ticker)
    rev0 = price * co.shares_m * 1e6 / co.ps
    shares = co.shares_m * 1e6
    n = 5
    r = _rng(co.ticker, "fin")
    if quarterly:
        ends = [pd.Timestamp(date.today()).to_period("Q").end_time.normalize() - pd.offsets.QuarterEnd(k + 1) for k in range(n)]
        scale = [0.25 * (1 + co.growth) ** (-k / 4) * (1 + r.uniform(-0.03, 0.03)) for k in range(n)]
    else:
        ends = [pd.Timestamp(year=date.today().year - 1 - k, month=12, day=31) for k in range(n)]
        scale = [(1 + co.growth) ** (-k) * (1 + r.uniform(-0.02, 0.02)) for k in range(n)]
    gm = min(0.8, max(0.25, co.margin + 0.32))
    rd_share = 0.12 if co.sector in ("Technology", "Healthcare") else 0.02
    cols = {k: [] for k in ("income", "balance", "cashflow")}
    inc_rows: dict[str, list] = {}
    bal_rows: dict[str, list] = {}
    cf_rows: dict[str, list] = {}

    def put(d, k, v):
        d.setdefault(k, []).append(v)

    for s_ in scale:
        rev = rev0 * s_
        margin = co.margin * (1 + r.uniform(-0.08, 0.08)) if co.margin > 0 else co.margin * (1 + r.uniform(-0.1, 0.1))
        ni = rev * margin
        interest = 0.01 * rev
        op = ni / 0.82 + interest if ni > 0 else ni + interest
        pretax = op - interest
        tax = max(0.0, pretax * 0.18)
        gp = rev * gm
        rd = rev * rd_share
        sga = gp - rd - op
        da = 0.04 * rev
        put(inc_rows, "Total Revenue", rev)
        put(inc_rows, "Cost Of Revenue", rev - gp)
        put(inc_rows, "Gross Profit", gp)
        put(inc_rows, "Research And Development", rd)
        put(inc_rows, "Selling General And Administration", sga)
        put(inc_rows, "Operating Income", op)
        put(inc_rows, "EBITDA", op + da)
        put(inc_rows, "Interest Expense", interest)
        put(inc_rows, "Pretax Income", pretax)
        put(inc_rows, "Tax Provision", tax)
        put(inc_rows, "Net Income", pretax - tax)
        put(inc_rows, "Diluted EPS", (pretax - tax) / shares)
        put(inc_rows, "Diluted Average Shares", shares)
        cash = 0.35 * rev * (1 if not quarterly else 4)
        ann = rev * (4 if quarterly else 1)
        assets = 1.5 * ann
        equity = 0.9 * ann
        debt = 0.25 * ann
        put(bal_rows, "Cash And Cash Equivalents", cash)
        put(bal_rows, "Other Short Term Investments", 0.05 * ann)
        put(bal_rows, "Receivables", 0.12 * ann)
        put(bal_rows, "Inventory", 0.08 * ann)
        put(bal_rows, "Current Assets", cash + 0.25 * ann)
        put(bal_rows, "Total Assets", assets)
        put(bal_rows, "Accounts Payable", 0.07 * ann)
        put(bal_rows, "Current Liabilities", 0.2 * ann)
        put(bal_rows, "Total Debt", debt)
        put(bal_rows, "Net Debt", debt - cash)
        put(bal_rows, "Total Liabilities Net Minority Interest", assets - equity)
        put(bal_rows, "Stockholders Equity", equity)
        put(bal_rows, "Retained Earnings", 0.6 * equity)
        put(bal_rows, "Ordinary Shares Number", shares)
        sbc = 0.03 * rev
        ocf = (pretax - tax) + da + sbc
        capex = -0.05 * rev
        buyback = -0.03 * rev if co.margin > 0 else 0.0
        divs = -0.01 * rev if co.margin > 0.05 else 0.0
        put(cf_rows, "Operating Cash Flow", ocf)
        put(cf_rows, "Capital Expenditure", capex)
        put(cf_rows, "Free Cash Flow", ocf + capex)
        put(cf_rows, "Depreciation And Amortization", da)
        put(cf_rows, "Stock Based Compensation", sbc)
        put(cf_rows, "Repurchase Of Capital Stock", buyback)
        put(cf_rows, "Cash Dividends Paid", divs)
        put(cf_rows, "Issuance Of Debt", 0.02 * rev)
        put(cf_rows, "Repayment Of Debt", -0.02 * rev)
        put(cf_rows, "Investing Cash Flow", capex - 0.02 * rev)
        put(cf_rows, "Financing Cash Flow", buyback + divs)
    return {"income": pd.DataFrame(inc_rows, index=ends).T, "balance": pd.DataFrame(bal_rows, index=ends).T,
            "cashflow": pd.DataFrame(cf_rows, index=ends).T}


# ------------------------------------------------------------------------------------------ news
_PRODUCTS = {"Technology": ["accelerator", "platform", "developer toolkit"], "Healthcare": ["trial", "care programme"],
             "Industrials": ["fleet contract", "service programme"], "Energy": ["drilling programme", "pipeline project"],
             "Financials": ["savings product", "digital banking app"], "Consumer Cyclical": ["store format", "product line"],
             "Consumer Defensive": ["product line", "packaging design"], "Utilities": ["grid upgrade", "solar project"],
             "Basic Materials": ["production line", "recycling process"], "Communication Services": ["series", "title"],
             "Real Estate": ["development", "leasing programme"]}


def _headlines(co: U.Company) -> list[tuple[str, str]]:
    short = co.name.split()[0]
    prod = _PRODUCTS.get(co.sector, ["product line"])
    r = _rng(co.ticker, "news")
    g = int(abs(co.growth) * 100)
    items = [
        (f"{co.name} reports quarterly results; revenue {'up' if co.growth >= 0 else 'down'} {max(g, 1)}% from a year earlier",
         f"{short} published results for its most recent quarter. All figures in this demo are invented."),
        (f"{short} unveils new {prod[0]} at its imaginary annual event",
         f"{short} showed the {prod[0]} to invented customers and invented press."),
        (f"{short} names new chief financial officer",
         f"The board of {short} appointed a new finance chief, effective next month."),
        (f"{short} faces delay on key component, shipments pushed back a quarter",
         f"{short} said a supplier problem would slow some deliveries."),
        (f"{short} expands partnership with Example Corp.",
         f"The two fictional companies said they would work together on a {prod[-1]}."),
        (f"{short} to present at Imaginary Industry Conference next month",
         f"Management will speak on a panel; a webcast will be available."),
        (f"{short} opens new facility, adding 400 jobs",
         f"The new site is the company's fifth in the invented region of Nordland."),
        (f"{short} shares move in busy session as volume runs above average",
         f"Trading in {short} was heavier than usual in the demo market."),
        (f"{short} declares quarterly dividend" if co.margin > 0.05 else f"{short} extends research programme into new phase",
         f"The board approved the payment, according to a filing." if co.margin > 0.05 else f"{short} said the next phase would begin soon."),
        (f"{short} settles minor legal dispute, no material impact expected",
         f"{short} said the matter had been resolved without admission of fault."),
        (f"{short} cuts forecast for the year, citing weaker demand" if r.rand() < 0.5 else f"{short} raises forecast for the year",
         f"Management updated its outlook for the full year."),
        (f"{short} files annual report with the (imaginary) regulator",
         f"The document is available on the company website."),
    ]
    return items


def _news(co: U.Company) -> list[dict]:
    now = datetime.now(timezone.utc)
    r = _rng(co.ticker, "news-t")
    out = []
    hours = 0.0
    for i, (title, summary) in enumerate(_headlines(co)):
        hours += float(r.uniform(1.0, 9.0)) * (1 + i * 0.35)
        ts = (now - timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
        out.append({"id": f"demo-{co.ticker}-{i}", "content": {
            "title": title, "summary": summary, "pubDate": ts,
            "provider": {"displayName": U.NEWS_SOURCES[(zlib.crc32(title.encode()) % len(U.NEWS_SOURCES))]},
            "canonicalUrl": {"url": ""}}})
    return out


# ------------------------------------------------------------------------------------------ options
def _bs(kind: str, s: float, k: float, t: float, sigma: float, r: float = 0.03) -> float:
    from scipy.stats import norm
    d1 = (math.log(s / k) + (r + 0.5 * sigma**2) * t) / (sigma * math.sqrt(t))
    d2 = d1 - sigma * math.sqrt(t)
    if kind == "C":
        return s * norm.cdf(d1) - k * math.exp(-r * t) * norm.cdf(d2)
    return k * math.exp(-r * t) * norm.cdf(-d2) - s * norm.cdf(-d1)


def _expiries() -> list[str]:
    d = date.today()
    out = []
    while len(out) < 4:
        d += timedelta(days=1)
        if d.weekday() == 4 and (d - date.today()).days >= 5:
            out.append(d.isoformat())
    return out


def _chain(co: U.Company, exp: str) -> SimpleNamespace:
    s = _last(co.ticker)
    t = max((date.fromisoformat(exp) - date.today()).days, 1) / 365
    step = 5.0 if s > 150 else 2.5 if s > 50 else 1.0
    centre = round(s / step) * step
    strikes = [centre + step * i for i in range(-8, 9)]
    r = _rng(co.ticker, f"opt-{exp}")
    sigma = 0.30 + 0.18 * co.beta * 0.5
    frames = {}
    for kind, name in (("C", "calls"), ("P", "puts")):
        rows = []
        for k in strikes:
            iv = sigma * (1 + 0.02 * abs(k - s) / step)
            px = max(_bs(kind, s, k, t, iv), 0.01)
            oi = int(r.uniform(200, 6000) * math.exp(-abs(k - s) / (6 * step)))
            vol = int(oi * r.uniform(0.02, 0.5))
            if r.rand() < 0.07:
                vol = int(oi * r.uniform(2.5, 5) + 600)  # an "unusual" line now and then
            rows.append({"contractSymbol": f"{co.ticker}{exp.replace('-', '')[2:]}{kind}{int(k * 1000):08d}", "strike": k,
                         "lastPrice": round(px, 2), "bid": round(px * 0.97, 2), "ask": round(px * 1.03, 2), "volume": vol,
                         "openInterest": oi, "impliedVolatility": round(iv, 4),
                         "inTheMoney": (k < s) if kind == "C" else (k > s)})
        frames[name] = pd.DataFrame(rows)
    return SimpleNamespace(calls=frames["calls"], puts=frames["puts"])


# ------------------------------------------------------------------------------------------ the Ticker
class Ticker:
    def __init__(self, symbol: str):
        self.symbol = symbol.upper()
        self.co = U.BY_TICKER.get(self.symbol)
        if self.co is None and self.symbol not in U.ANCHORS:
            raise ValueError(f"{self.symbol} is not part of the demo universe")

    # ---- profile
    @property
    def info(self) -> dict:
        co = self.co
        if co is None:  # indices, sector funds, currencies...
            name = {**U.INDICES, **U.SECTORS, **U.FX, **U.COMMODITIES, **U.FUTURES, **U.CRYPTO}.get(self.symbol, self.symbol)
            return {"longName": f"{name} {U.TAG}", "shortName": name, "quoteType": "INDEX", "currency": "USD",
                    "fullExchangeName": "Demo Exchange"}
        price = _last(co.ticker)
        bars = _MD.get_bars(co.ticker, period="1y")
        shares = co.shares_m * 1e6
        mcap = price * shares
        rev = mcap / co.ps
        ni = rev * co.margin
        eps = ni / shares
        r = _rng(co.ticker, "info")
        pe = price / eps if eps > 0 else None
        div_y = round(0.004 + 0.02 * r.rand(), 4) if co.margin > 0.05 and co.sector != "Technology" else (0.0045 if co.margin > 0.2 else None)
        return {
            "longName": f"{co.name} {U.TAG}", "shortName": co.name, "quoteType": "EQUITY",
            "fullExchangeName": "Demo Exchange", "exchange": "DEMO", "sector": co.sector, "industry": co.industry,
            "currency": "USD", "marketCap": mcap, "enterpriseValue": mcap * 1.03,
            "trailingPE": pe, "forwardPE": pe / (1 + co.growth) if pe else None,
            "trailingPegRatio": (pe / (co.growth * 100)) if pe and co.growth > 0 else None,
            "priceToSalesTrailing12Months": co.ps, "priceToBook": co.ps / 0.9,
            "enterpriseToEbitda": (mcap * 1.03) / (rev * (co.margin * 1.5 + 0.06)) if co.margin > 0 else None,
            "dividendYield": div_y, "beta": co.beta, "fiftyTwoWeekHigh": float(bars["high"].max()),
            "fiftyTwoWeekLow": float(bars["low"].min()), "averageVolume": float(bars["volume"].tail(60).mean()),
            "sharesOutstanding": shares, "floatShares": shares * 0.93, "grossMargins": min(0.8, max(0.25, co.margin + 0.32)),
            "operatingMargins": co.margin * 1.35, "profitMargins": co.margin, "returnOnEquity": co.margin / 0.9,
            "revenueGrowth": co.growth, "earningsGrowth": co.growth * 1.3, "debtToEquity": 0.25 / 0.9 * 100,
            "freeCashflow": rev * (co.margin + 0.02), "fullTimeEmployees": int(rev / 450_000),
            "targetMeanPrice": price * (1 + 0.08 + 0.1 * r.rand()), "recommendationKey": self._rating_key(),
            "numberOfAnalystOpinions": int(18 + 14 * r.rand()), "longBusinessSummary": co.summary,
            "shortPercentOfFloat": round(0.01 + 0.06 * r.rand(), 4), "shortRatio": round(1.2 + 3 * r.rand(), 2),
            "sharesShort": shares * 0.93 * 0.03, "sharesShortPriorMonth": shares * 0.93 * 0.028,
            "dateShortInterest": int((datetime.now() - timedelta(days=12)).timestamp()),
        }

    def _rating_key(self) -> str:
        row = self.recommendations.iloc[0]
        n = sum(row[k] for k in ("strongBuy", "buy", "hold", "sell", "strongSell")) or 1
        score = (row["strongBuy"] * 1 + row["buy"] * 2 + row["hold"] * 3 + row["sell"] * 4 + row["strongSell"] * 5) / n
        return "strong_buy" if score < 1.5 else "buy" if score < 2.5 else "hold" if score < 3.5 else "sell"

    # ---- analysts
    @property
    def recommendations(self) -> pd.DataFrame:
        r = _rng(self.symbol, "rec")
        rows = []
        base = np.array([6, 11, 9, 1, 0], dtype=float) + r.uniform(-2, 2, 5)
        for i, p in enumerate(["0m", "-1m", "-2m", "-3m"]):
            b = np.clip(np.round(base + r.uniform(-1.5, 1.5, 5) * (i + 1) / 2), 0, None)
            rows.append({"period": p, "strongBuy": int(b[0]), "buy": int(b[1]), "hold": int(b[2]), "sell": int(b[3]),
                         "strongSell": int(b[4])})
        return pd.DataFrame(rows)

    @property
    def upgrades_downgrades(self) -> pd.DataFrame:
        r = _rng(self.symbol, "ud")
        price = _last(self.symbol)
        grades = ["Buy", "Hold", "Sell", "Outperform", "Neutral", "Overweight", "Underperform"]
        rows = []
        for i in range(14):
            when = pd.Timestamp(date.today() - timedelta(days=int(3 + i * 11 + r.randint(0, 6))))
            frm = grades[r.randint(0, len(grades))]
            to = grades[r.randint(0, len(grades))]
            act = "main" if frm == to else ("up" if grades.index(to) < grades.index(frm) else "down")
            prior = round(price * r.uniform(0.85, 1.25), 0)
            cur = round(prior * r.uniform(0.92, 1.12), 0)
            rows.append({"GradeDate": when, "Firm": U.FIRMS[r.randint(0, len(U.FIRMS))], "ToGrade": to, "FromGrade": frm,
                         "Action": act, "priceTargetAction": "Raises" if cur > prior else "Lowers" if cur < prior else "Maintains",
                         "currentPriceTarget": cur, "priorPriceTarget": prior})
        return pd.DataFrame(rows).set_index("GradeDate").sort_index(ascending=False)

    @property
    def analyst_price_targets(self) -> dict:
        r = _rng(self.symbol, "pt")
        p = _last(self.symbol)
        return {"current": p, "low": round(p * 0.78, 2), "mean": round(p * (1.07 + 0.08 * r.rand()), 2),
                "median": round(p * (1.06 + 0.06 * r.rand()), 2), "high": round(p * 1.38, 2)}

    # ---- fundamentals
    def _fin(self, key: str, quarterly: bool) -> pd.DataFrame:
        if self.co is None:
            return pd.DataFrame()
        return _statements(self.co, quarterly)[key]

    income_stmt = property(lambda self: self._fin("income", False))
    balance_sheet = property(lambda self: self._fin("balance", False))
    cashflow = property(lambda self: self._fin("cashflow", False))
    quarterly_income_stmt = property(lambda self: self._fin("income", True))
    quarterly_balance_sheet = property(lambda self: self._fin("balance", True))
    quarterly_cashflow = property(lambda self: self._fin("cashflow", True))

    # ---- calendar, news, options
    @property
    def calendar(self) -> dict:
        co = self.co
        if co is None:
            return {}
        r = _rng(co.ticker, "cal")
        day = date.today() + timedelta(days=2 + zlib.crc32(co.ticker.encode()) % 18)
        shares = co.shares_m * 1e6
        rev = _last(co.ticker) * shares / co.ps
        return {"Earnings Date": [day], "Earnings Average": round(rev * co.margin / shares / 4 * r.uniform(0.95, 1.05), 2),
                "Revenue Average": rev / 4 * r.uniform(0.98, 1.03)}

    @property
    def news(self) -> list[dict]:
        return _news(self.co) if self.co else []

    @property
    def options(self) -> tuple[str, ...]:
        return tuple(_expiries()) if self.co else ()

    def option_chain(self, date: str | None = None):  # noqa: A002 - mirrors yfinance
        exp = date or _expiries()[0]
        return _chain(self.co, exp)

    @property
    def funds_data(self):
        raise AttributeError("no fund data in demo mode")


# ------------------------------------------------------------------------------------------ module level
def screen(kind: str = "day_gainers", count: int = 15, **_kw) -> dict:
    qs = _MD.get_quotes(U.TICKERS)
    rows = []
    for sym, q in qs.items():
        co = U.BY_TICKER.get(sym)
        if co is None or q.change_pct is None:
            continue
        rows.append({"symbol": sym, "shortName": co.name, "regularMarketPrice": q.last,
                     "regularMarketChangePercent": q.change_pct * 100, "regularMarketVolume": q.volume,
                     "marketCap": q.last * co.shares_m * 1e6})
    key = {"day_gainers": ("regularMarketChangePercent", True), "day_losers": ("regularMarketChangePercent", False),
           "most_actives": ("regularMarketVolume", True)}.get(kind, ("regularMarketChangePercent", True))
    rows.sort(key=lambda x: x[key[0]], reverse=key[1])
    return {"quotes": rows[:count]}


def download(*_a, **_k):
    raise RuntimeError("demo mode: no downloads")
