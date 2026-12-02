"""Broker interface. The simulated broker is the only implementation in version one.

A real broker (e.g. Alpaca paper/live) can be added later by implementing these
five methods - nothing else in the app needs to change.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from .models import Balance, Order, Position


class Broker(ABC):
    @abstractmethod
    def place_order(self, symbol: str, side: str, qty: float, order_type: str = "market",
                    limit_price: float | None = None, stop_price: float | None = None,
                    tif: str = "day", note: str | None = None, setup: str | None = None) -> Order:
        ...

    @abstractmethod
    def cancel_order(self, order_id: int) -> Order:
        ...

    @abstractmethod
    def get_orders(self, status: str | None = None, symbol: str | None = None, limit: int = 500) -> list[Order]:
        ...

    @abstractmethod
    def get_positions(self) -> list[Position]:
        ...

    @abstractmethod
    def get_balance(self) -> Balance:
        ...
