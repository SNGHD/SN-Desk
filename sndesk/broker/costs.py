"""Commission, spread, slippage/impact and liquidity model.

Shared by the paper broker, replay mode and the backtester so that simulated
results use exactly the same cost assumptions everywhere.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class CostModel:
    commission_per_share: float = 0.005
    commission_min: float = 1.0
    commission_max_pct: float = 0.01   # cap as a fraction of trade value
    spread_bps: float = 5.0            # assumed full spread when no bid/ask is available
    slippage_bps: float = 2.0          # fixed slippage on top of the spread
    impact_bps: float = 100.0          # square-root impact: impact_bps * sqrt(qty / ADV)
    max_participation: float = 0.10    # max share of a bar's volume one order may take

    @classmethod
    def from_config(cls, section: dict) -> "CostModel":
        fields = cls.__dataclass_fields__
        return cls(**{k: float(v) for k, v in section.items() if k in fields})

    def commission(self, qty: float, price: float) -> float:
        if qty <= 0:
            return 0.0
        c = max(self.commission_min, qty * self.commission_per_share)
        if self.commission_max_pct:
            c = min(c, qty * price * self.commission_max_pct)
        return round(c, 4)

    def execution_price(self, side: str, last: float, bid: float | None, ask: float | None,
                        qty: float, adv: float | None = None) -> tuple[float, float]:
        """Return (fill price, slippage cost per share vs. mid)."""
        if bid and ask and 0 < bid <= ask:
            mid = (bid + ask) / 2
            base = ask if side == "buy" else bid
        else:
            mid = last
            half = last * self.spread_bps / 2 / 1e4
            base = last + half if side == "buy" else last - half
        slip = self.slippage_bps
        if adv and adv > 0 and self.impact_bps:
            slip += self.impact_bps * math.sqrt(min(1.0, qty / adv))
        adj = base * slip / 1e4
        price = base + adj if side == "buy" else base - adj
        return price, abs(price - mid)

    def fillable_qty(self, remaining: float, bar_volume: float | None) -> float:
        if not bar_volume or bar_volume <= 0 or not self.max_participation:
            return remaining
        cap = math.floor(bar_volume * self.max_participation)
        return min(remaining, max(1.0, cap))
