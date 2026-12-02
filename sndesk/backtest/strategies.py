"""Built-in strategies. Copy one as a template for your own."""
from __future__ import annotations

import pandas as pd

from .engine import Context, Strategy


class BuyAndHold(Strategy):
    name = "buy_and_hold"

    def on_bar(self, ctx: Context) -> None:
        if ctx.state.get("done"):
            return
        syms = ctx.universe
        if not syms:
            return
        for s in syms:
            ctx.order_target_percent(s, 0.99 / len(syms), "initial allocation")
        ctx.state["done"] = True


class SMACross(Strategy):
    """Hold each symbol (equal weight) while its fast SMA is above its slow SMA."""

    name = "sma_cross"
    params = {"fast": 50, "slow": 200}

    def on_bar(self, ctx: Context) -> None:
        fast, slow = int(self.params["fast"]), int(self.params["slow"])
        syms = ctx.universe
        if not syms:
            return
        want = []
        for s in syms:
            h = ctx.history(s, slow + 1)
            if len(h) < slow:
                continue
            if h.tail(fast).mean() > h.mean():
                want.append(s)
        w = 0.98 / len(syms)
        for s in syms:
            if s in want and ctx.position(s) == 0:
                ctx.order_target_percent(s, w, f"SMA{fast}>SMA{slow}")
            elif s not in want and ctx.position(s) > 0:
                ctx.order(s, -ctx.position(s), f"SMA{fast}<SMA{slow}")


class Momentum(Strategy):
    """Every ``rebalance`` days hold the top N by 12-1 style momentum (skip the last month)."""

    name = "momentum"
    params = {"lookback": 126, "skip": 21, "top_n": 5, "rebalance": 21}

    def on_bar(self, ctx: Context) -> None:
        p = self.params
        if ctx.i % int(p["rebalance"]) != 0:
            return
        scores = {}
        for s in ctx.universe:
            h = ctx.history(s, int(p["lookback"]) + int(p["skip"]) + 1)
            if len(h) < int(p["lookback"]) + int(p["skip"]):
                continue
            scores[s] = h.iloc[-1 - int(p["skip"])] / h.iloc[0] - 1
        if not scores:
            return
        top = [s for s, _ in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[: int(p["top_n"])]]
        for s in list(ctx.positions):
            if s not in top:
                ctx.order(s, -ctx.position(s), "dropped from top momentum")
        for s in top:
            ctx.order_target_percent(s, 0.98 / len(top), "top momentum")


class InsiderCluster(Strategy):
    """Buy when >= min_insiders different insiders bought within ``window`` days
    (visible from the SEC filing time), hold for ``hold_days`` trading days."""

    name = "insider_cluster"
    params = {"min_insiders": 3, "window": 14, "hold_days": 63, "max_positions": 10, "min_value": 50_000}

    def on_bar(self, ctx: Context) -> None:
        p = self.params
        held = ctx.state.setdefault("entry", {})
        for s, entry_i in list(held.items()):
            if ctx.i - entry_i >= int(p["hold_days"]) and ctx.position(s) > 0:
                ctx.order(s, -ctx.position(s), "holding period over")
                held.pop(s)
        ev = ctx.events("insider_buys", lookback_days=int(p["window"]))
        if ev.empty:
            return
        g = ev[ev["value"] >= float(p["min_value"]) / 3].groupby("ticker")["owner_cik"].nunique()
        signals = [t for t, n in g.items() if n >= int(p["min_insiders"]) and t not in held]
        slots = int(p["max_positions"]) - len(held)
        for t in signals[: max(0, slots)]:
            if ctx.price(t):
                ctx.order_target_percent(t, 0.98 / int(p["max_positions"]), f"cluster buy ({g[t]} insiders)")
                held[t] = ctx.i


STRATEGIES = {c.name: c for c in (BuyAndHold, SMACross, Momentum, InsiderCluster)}


def insider_events_frame(db) -> pd.DataFrame:
    """Insider purchases with the time they became public (SEC acceptance time)."""
    df = db.df("SELECT ticker, owner_cik, value, tx_date, filed_at FROM insider_tx "
               "WHERE code='P' AND noise_reason IS NULL AND ticker IS NOT NULL")
    if df.empty:
        return df
    df["known_at"] = pd.to_datetime(df["filed_at"].fillna(df["tx_date"]), utc=True, errors="coerce", format="mixed")
    return df.dropna(subset=["known_at"])
