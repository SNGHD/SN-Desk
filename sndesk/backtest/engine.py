"""Event-driven daily backtester built to avoid the classic biases.

* No lookahead: the strategy runs after the close of day t and only sees data up
  to t; its orders fill at the *next* day's open.
* Point-in-time data: history handed to the strategy is split-adjusted only for
  splits that had happened by day t; insider events are visible from their
  SEC *filing* time, not the trade date.
* Splits and dividends: simulated on raw prices - share counts change on the
  split date and cash dividends are credited on the ex-date.
* Survivorship: pass a point-in-time universe (CSV of date,ticker membership or
  a function date -> tickers). Symbols whose data ends are liquidated at their
  last price. A warning is attached when a static, present-day list is used.
* Realistic costs: the same CostModel (commission, spread, slippage, impact,
  volume participation cap) as the paper broker.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Iterable

import numpy as np
import pandas as pd

from ..analytics import risk
from ..broker.costs import CostModel
from ..marketdata.base import MarketData

log = logging.getLogger(__name__)
Universe = Iterable[str] | Callable[[pd.Timestamp], list[str]] | pd.DataFrame


def raw_from_split_adjusted(df: pd.DataFrame) -> pd.DataFrame:
    """Rebuild raw prices from split-adjusted ones using the 'splits' column.

    Adds 'adj_factor' = product of split ratios *after* each date, so that
    raw = split_adjusted * adj_factor.
    """
    df = df.copy()
    splits = df["splits"].fillna(0.0) if "splits" in df else pd.Series(0.0, index=df.index)
    ratio = splits.where(splits > 0, 1.0)
    # factor for date t = prod(ratio for split dates > t)
    after = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
    df["adj_factor"] = after
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * after
    if "volume" in df:
        df["volume"] = df["volume"] / after
    if "dividends" in df:
        df["dividends"] = df["dividends"].fillna(0.0) * after
    return df


@dataclass
class Trade:
    date: str
    symbol: str
    side: str
    qty: float
    price: float
    commission: float
    slippage: float
    note: str = ""


@dataclass
class BacktestResult:
    equity: pd.Series
    benchmark: pd.Series
    trades: pd.DataFrame
    positions: pd.DataFrame
    metrics: dict
    warnings: list[str] = field(default_factory=list)
    params: dict = field(default_factory=dict)

    def summary_table(self) -> pd.DataFrame:
        keys = ["total_return", "cagr", "volatility", "sharpe", "sortino", "max_drawdown", "calmar", "beta", "alpha",
                "var95_1d", "trades", "turnover", "costs_paid", "exposure"]
        return pd.DataFrame([{"metric": k, "value": self.metrics.get(k)} for k in keys])


class Context:
    """What a strategy can see and do on each bar."""

    def __init__(self, engine: "BacktestEngine"):
        self._e = engine
        self.today: pd.Timestamp | None = None
        self.i = 0
        self.state: dict = {}

    @property
    def universe(self) -> list[str]:
        return self._e.universe_at(self.today)

    @property
    def cash(self) -> float:
        return self._e.cash

    @property
    def equity(self) -> float:
        return self._e.equity_now

    def position(self, symbol: str) -> float:
        return self._e.positions.get(symbol.upper(), 0.0)

    @property
    def positions(self) -> dict[str, float]:
        return {k: v for k, v in self._e.positions.items() if v > 0}

    def price(self, symbol: str) -> float | None:
        return self._e.close_raw(symbol.upper(), self.today)

    def history(self, symbol: str, n: int | None = None, field: str = "close") -> pd.Series:
        """Prices up to and including today's close, adjusted only for splits known today."""
        df = self._e.data.get(symbol.upper())
        if df is None:
            return pd.Series(dtype=float)
        sub = df.loc[:self.today]
        if sub.empty:
            return pd.Series(dtype=float)
        factor_today = sub["adj_factor"].iloc[-1]
        s = sub[field] / sub["adj_factor"] * factor_today if field in ("open", "high", "low", "close") else sub[field]
        return s.tail(n) if n else s

    def order(self, symbol: str, qty: float, note: str = "") -> None:
        if qty:
            self._e.pending.append({"symbol": symbol.upper(), "qty": float(qty), "note": note, "age": 0})

    def order_target_value(self, symbol: str, value: float, note: str = "") -> None:
        px = self.price(symbol)
        if not px:
            return
        target = math.floor(max(0.0, value) / px)
        delta = target - self.position(symbol) - self._e.pending_qty(symbol)
        if delta:
            self.order(symbol, delta, note)

    def order_target_percent(self, symbol: str, pct: float, note: str = "") -> None:
        self.order_target_value(symbol, self.equity * pct, note)

    def events(self, kind: str = "insider_buys", lookback_days: int = 30) -> pd.DataFrame:
        return self._e.events_known(kind, self.today, lookback_days)


class Strategy:
    """Subclass and implement ``on_bar``. ``params`` are set from the constructor kwargs."""

    name = "strategy"
    params: dict = {}

    def __init__(self, **params):
        self.params = {**self.params, **params}

    def init(self, ctx: Context) -> None:
        pass

    def on_bar(self, ctx: Context) -> None:
        raise NotImplementedError


class BacktestEngine:
    def __init__(self, md: MarketData, start: str | date, end: str | date | None = None,
                 universe: Universe = (), initial_cash: float = 100_000.0, costs: CostModel | None = None,
                 benchmark: str = "SPY", rf: float = 0.0, warmup_days: int = 400,
                 events: dict[str, pd.DataFrame] | None = None, max_order_age: int = 5):
        self.md = md
        self.start = pd.Timestamp(start)
        self.end = pd.Timestamp(end) if end else pd.Timestamp.today().normalize()
        self.universe_spec = universe
        self.initial_cash = initial_cash
        self.costs = costs or CostModel()
        self.benchmark = benchmark.upper()
        self.rf = rf
        self.warmup_days = warmup_days
        self.event_frames = events or {}
        self.max_order_age = max_order_age
        self.warnings: list[str] = []
        self.data: dict[str, pd.DataFrame] = {}
        self._loaded = False

    # --------------------------------------------------------------- data
    def all_symbols(self) -> list[str]:
        u = self.universe_spec
        if isinstance(u, pd.DataFrame):
            return sorted(u["ticker"].str.upper().unique())
        if callable(u):
            return []
        return sorted({s.upper() for s in u})

    def universe_at(self, day: pd.Timestamp) -> list[str]:
        u = self.universe_spec
        if isinstance(u, pd.DataFrame):  # columns: date, ticker (membership snapshots)
            d = day.tz_localize(None) if day.tzinfo else day
            snap = u[pd.to_datetime(u["date"]) <= d]
            if snap.empty:
                return []
            last = snap["date"].max()
            return sorted(snap[snap["date"] == last]["ticker"].str.upper())
        if callable(u):
            return [s.upper() for s in u(day)]
        return [s for s in self.all_symbols() if s in self.data and day in self.data[s].index]

    def load(self, extra: Iterable[str] = ()) -> None:
        if self._loaded:
            return
        syms = sorted(set(self.all_symbols()) | {s.upper() for s in extra} | {self.benchmark})
        if not isinstance(self.universe_spec, pd.DataFrame) and not callable(self.universe_spec):
            self.warnings.append("Static present-day universe: results may include survivorship bias. "
                                 "Pass a point-in-time membership file for unbiased tests.")
        start = self.start - pd.Timedelta(days=self.warmup_days)
        for s in syms:
            try:
                df = self.md.get_bars(s, start=start, end=self.end + pd.Timedelta(days=1), interval="1d")
            except Exception as exc:
                self.warnings.append(f"{s}: no data ({exc})")
                continue
            if df.empty:
                self.warnings.append(f"{s}: no data")
                continue
            df = df.copy()
            df.index = df.index.tz_convert("America/New_York").normalize().tz_localize(None)
            df = df[~df.index.duplicated(keep="last")]
            if getattr(self.md, "split_adjusted", True):
                df = raw_from_split_adjusted(df)
            else:
                ratio = df["splits"].where(df["splits"] > 0, 1.0) if "splits" in df else pd.Series(1.0, index=df.index)
                df["adj_factor"] = ratio[::-1].cumprod()[::-1].shift(-1).fillna(1.0)
            for c in ("dividends", "splits"):
                if c not in df:
                    df[c] = 0.0
            self.data[s] = df
        if self.benchmark not in self.data:
            raise RuntimeError(f"benchmark {self.benchmark} has no data - cannot build a trading calendar")
        self._loaded = True

    def close_raw(self, symbol: str, day: pd.Timestamp) -> float | None:
        df = self.data.get(symbol)
        if df is None:
            return None
        sub = df["close"].loc[:day]
        return float(sub.iloc[-1]) if len(sub) else None

    def events_known(self, kind: str, day: pd.Timestamp, lookback_days: int) -> pd.DataFrame:
        ev = self.event_frames.get(kind)
        if ev is None or ev.empty:
            return pd.DataFrame()
        known_at = pd.to_datetime(ev["known_at"], utc=True).dt.tz_convert("America/New_York").dt.tz_localize(None)
        # filed after 16:00 -> only usable for the next session's decision
        cutoff = day + pd.Timedelta(hours=16)
        mask = (known_at <= cutoff) & (known_at > cutoff - pd.Timedelta(days=lookback_days))
        return ev[mask]

    def pending_qty(self, symbol: str) -> float:
        return sum(o["qty"] for o in self.pending if o["symbol"] == symbol.upper())

    # ---------------------------------------------------------------- run
    def run(self, strategy: Strategy) -> BacktestResult:
        self.load()
        cal = self.data[self.benchmark].loc[self.start:self.end].index
        if len(cal) < 2:
            raise RuntimeError("not enough trading days in the selected period")
        self.cash = self.initial_cash
        self.positions: dict[str, float] = {}
        self.pending: list[dict] = []
        trades: list[Trade] = []
        equity, exposure, pos_rows = [], [], []
        costs_paid = 0.0
        traded_value = 0.0
        ctx = Context(self)
        ctx.today = cal[0]
        strategy.init(ctx)
        last_seen: dict[str, pd.Timestamp] = {s: df.index[-1] for s, df in self.data.items()}

        for i, day in enumerate(cal):
            ctx.today, ctx.i = day, i
            # 1) corporate actions effective today
            for s, qty in list(self.positions.items()):
                df = self.data.get(s)
                if df is None or day not in df.index or qty <= 0:
                    continue
                bar = df.loc[day]
                if bar["splits"] and bar["splits"] > 0:
                    self.positions[s] = qty * float(bar["splits"])
                    trades.append(Trade(str(day.date()), s, "split", qty * (float(bar["splits"]) - 1), 0, 0, 0,
                                        f"split {bar['splits']:g}:1"))
                if bar["dividends"] and bar["dividends"] > 0:
                    amt = self.positions[s] * float(bar["dividends"])
                    self.cash += amt
                    trades.append(Trade(str(day.date()), s, "dividend", self.positions[s], float(bar["dividends"]),
                                        0, 0, f"cash {amt:.2f}"))
            # 2) fill yesterday's orders at today's open
            still = []
            for o in self.pending:
                df = self.data.get(o["symbol"])
                if df is None or day not in df.index:
                    o["age"] += 1
                    if o["age"] <= self.max_order_age:
                        still.append(o)
                    continue
                bar = df.loc[day]
                side = "buy" if o["qty"] > 0 else "sell"
                qty = abs(o["qty"])
                if side == "sell":
                    qty = min(qty, self.positions.get(o["symbol"], 0.0))  # no shorting
                qty = math.floor(self.costs.fillable_qty(qty, float(bar["volume"]) or None))
                if qty <= 0:
                    continue
                adv = float(df["volume"].loc[:day].tail(21).iloc[:-1].mean()) if len(df.loc[:day]) > 2 else None
                price, slip = self.costs.execution_price(side, float(bar["open"]), None, None, qty, adv)
                comm = self.costs.commission(qty, price)
                if side == "buy":
                    affordable = math.floor(max(0.0, self.cash - comm) / price)
                    qty = min(qty, affordable)
                    if qty <= 0:
                        continue
                    comm = self.costs.commission(qty, price)
                    self.cash -= qty * price + comm
                    self.positions[o["symbol"]] = self.positions.get(o["symbol"], 0.0) + qty
                else:
                    self.cash += qty * price - comm
                    self.positions[o["symbol"]] -= qty
                costs_paid += comm + slip * qty
                traded_value += qty * price
                trades.append(Trade(str(day.date()), o["symbol"], side, qty, price, comm, slip * qty, o["note"]))
                remaining = abs(o["qty"]) - qty
                if remaining >= 1 and o["age"] < self.max_order_age and side == "buy":
                    still.append({**o, "qty": remaining, "age": o["age"] + 1})
                elif remaining >= 1 and side == "sell" and self.positions.get(o["symbol"], 0) > 0:
                    still.append({**o, "qty": -min(remaining, self.positions[o["symbol"]]), "age": o["age"] + 1})
            self.pending = still
            # 3) delistings: data ended -> liquidate at last close
            for s, qty in list(self.positions.items()):
                if qty > 0 and last_seen.get(s) is not None and last_seen[s] < day and last_seen[s] < cal[-1]:
                    px = self.close_raw(s, day)
                    self.cash += qty * (px or 0)
                    trades.append(Trade(str(day.date()), s, "delisted", qty, px or 0, 0, 0, "data ended - liquidated"))
                    self.positions[s] = 0.0
                    self.warnings.append(f"{s}: data ended {last_seen[s].date()} - position liquidated at last close")
            self.positions = {k: v for k, v in self.positions.items() if v > 1e-9}
            # 4) mark to market
            mv = sum(q * (self.close_raw(s, day) or 0.0) for s, q in self.positions.items())
            self.equity_now = self.cash + mv
            equity.append(self.equity_now)
            exposure.append(mv / self.equity_now if self.equity_now else 0)
            if i % 21 == 0 or i == len(cal) - 1:
                pos_rows.append({"date": day, **{s: q for s, q in self.positions.items()}})
            # 5) strategy decides after the close (orders fill tomorrow)
            if i < len(cal) - 1:
                strategy.on_bar(ctx)

        eq = pd.Series(equity, index=cal, name="equity")
        bench_df = self.data[self.benchmark]
        bench_tr = (bench_df["adj_close"] if "adj_close" in bench_df and bench_df["adj_close"].notna().all()
                    else bench_df["close"] / bench_df["adj_factor"]).loc[cal[0]:cal[-1]]
        bench = bench_tr / bench_tr.iloc[0] * self.initial_cash
        metrics = risk.summary(eq, bench, rf=self.rf)
        bm = risk.summary(bench)
        metrics.update({"trades": sum(1 for t in trades if t.side in ("buy", "sell")), "costs_paid": costs_paid,
                        "turnover": traded_value / np.mean(equity) / max(1e-9, len(cal) / 252),
                        "exposure": float(np.mean(exposure)), "final_equity": float(eq.iloc[-1]),
                        "benchmark_return": bm.get("total_return"), "benchmark_cagr": bm.get("cagr"),
                        "benchmark_max_drawdown": bm.get("max_drawdown")})
        return BacktestResult(equity=eq, benchmark=bench, trades=pd.DataFrame([t.__dict__ for t in trades]),
                              positions=pd.DataFrame(pos_rows), metrics=metrics,
                              warnings=list(dict.fromkeys(self.warnings)), params=dict(strategy.params))


def load_universe_file(path: str) -> pd.DataFrame:
    """CSV with columns date,ticker - one row per member per snapshot date."""
    df = pd.read_csv(path)
    df.columns = [c.lower() for c in df.columns]
    df["date"] = pd.to_datetime(df["date"])
    return df
