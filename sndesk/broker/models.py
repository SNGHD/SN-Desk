"""Order, fill, position and balance data types."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum

EPS = 1e-9


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class OrderStatus(str, Enum):
    PENDING = "pending"
    PARTIAL = "partial"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    EXPIRED = "expired"


OPEN_STATUSES = (OrderStatus.PENDING.value, OrderStatus.PARTIAL.value)


@dataclass
class Order:
    id: int
    account: str
    symbol: str
    side: str
    qty: float
    order_type: str
    limit_price: float | None
    stop_price: float | None
    tif: str
    status: str
    filled_qty: float
    avg_fill_price: float | None
    triggered: int
    created_at: str
    updated_at: str
    note: str | None = None
    reject_reason: str | None = None
    status_detail: str | None = None

    @property
    def remaining(self) -> float:
        return max(0.0, self.qty - self.filled_qty)

    @property
    def is_open(self) -> bool:
        return self.status in OPEN_STATUSES

    def as_dict(self) -> dict:
        d = asdict(self)
        d["remaining"] = self.remaining
        return d

    @classmethod
    def from_row(cls, row: dict) -> "Order":
        return cls(**{k: row[k] for k in cls.__dataclass_fields__})


@dataclass
class Fill:
    id: int
    order_id: int
    account: str
    symbol: str
    side: str
    qty: float
    price: float
    commission: float
    slippage_cost: float
    ts: str


@dataclass
class Position:
    symbol: str
    qty: float
    avg_cost: float
    realized_pnl: float
    opened_at: str | None = None
    last_price: float | None = None
    day_change_pct: float | None = None

    @property
    def cost_basis(self) -> float:
        return self.qty * self.avg_cost

    @property
    def market_value(self) -> float | None:
        return None if self.last_price is None else self.qty * self.last_price

    @property
    def unrealized_pnl(self) -> float | None:
        mv = self.market_value
        return None if mv is None else mv - self.cost_basis

    @property
    def unrealized_pct(self) -> float | None:
        u = self.unrealized_pnl
        return None if u is None or not self.cost_basis else u / self.cost_basis

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(cost_basis=self.cost_basis, market_value=self.market_value,
                 unrealized_pnl=self.unrealized_pnl, unrealized_pct=self.unrealized_pct)
        return d


@dataclass
class Balance:
    account: str
    starting_cash: float
    cash: float
    reserved_cash: float
    market_value: float
    realized_pnl: float
    unrealized_pnl: float
    commissions: float

    @property
    def equity(self) -> float:
        return self.cash + self.market_value

    @property
    def buying_power(self) -> float:
        return max(0.0, self.cash - self.reserved_cash)

    @property
    def total_return(self) -> float:
        return self.equity / self.starting_cash - 1 if self.starting_cash else 0.0

    def as_dict(self) -> dict:
        d = asdict(self)
        d.update(equity=self.equity, buying_power=self.buying_power, total_return=self.total_return)
        return d
