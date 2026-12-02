"""Demo prices: synthetic random walks for the invented universe only."""
from __future__ import annotations

from ..marketdata.synthetic import SyntheticMarketData
from ..netio import SourceError
from . import universe as U


class DemoMarketData(SyntheticMarketData):
    """Synthetic prices that end where ``universe.ANCHORS`` says. Symbols outside the invented universe are refused,
    so typing a real ticker never produces made-up numbers under a real name."""

    name = "demo"

    def __init__(self) -> None:
        super().__init__(anchors=U.ANCHORS, salts=U.SALTS)

    def daily(self, symbol: str):
        if symbol.upper() not in U.ANCHORS:
            raise SourceError(f"{symbol.upper()} is not in the demo universe. Demo tickers: {', '.join(U.TICKERS)}")
        return super().daily(symbol)
