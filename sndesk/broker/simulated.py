"""Simulated (paper) broker - fake money only.

* Market, limit, stop and stop-limit orders, day or GTC
* Lifecycle: pending -> partial -> filled, or cancelled / rejected / expired
* Positions with average cost (commissions included) and realized/unrealized P&L
* Commission + spread + slippage/impact via CostModel, volume-based partial fills
* No shorting and no margin in version one: such orders are rejected
* Every order event and fill is written to the orders log and the database
"""
from __future__ import annotations

import logging
import math
import threading

from ..db import Database
from ..events import EventBus
from ..log import order_log
from ..marketdata.base import MarketData, Quote
from ..util import iso, market_is_open
from .base import Broker
from .costs import CostModel
from .models import EPS, OPEN_STATUSES, Balance, Order, OrderStatus, OrderType, Position, Side

log = logging.getLogger(__name__)
SESSION_SECONDS = 6.5 * 3600


class OrderError(ValueError):
    """Malformed order (bad side/type/qty/prices)."""


class SimulatedBroker(Broker):
    def __init__(self, db: Database, md: MarketData, costs: CostModel | None = None, account: str = "paper",
                 starting_cash: float = 100_000.0, bus: EventBus | None = None,
                 fill_when_closed: bool = False, check_interval_s: float = 15.0):
        self.db = db
        self.md = md
        self.costs = costs or CostModel()
        self.account = account
        self.bus = bus
        self.fill_when_closed = fill_when_closed
        self.check_interval_s = check_interval_s
        self._lock = threading.RLock()
        self.db.execute(
            "INSERT OR IGNORE INTO accounts(name, starting_cash, cash, created_at) VALUES(?,?,?,?)",
            (account, starting_cash, starting_cash, iso()),
        )

    # ================================================================ helpers
    def _emit(self, kind: str, data: dict) -> None:
        if self.bus:
            self.bus.publish(kind, {"account": self.account, **data})

    def _acct(self) -> dict:
        return self.db.one("SELECT * FROM accounts WHERE name=?", (self.account,)) or {}

    def _now(self) -> str:
        return iso(self.md.now())

    def reset(self, starting_cash: float | None = None) -> None:
        cash = starting_cash if starting_cash is not None else self._acct().get("starting_cash", 100_000.0)
        with self.db.transaction():
            for table in ("orders", "fills", "positions", "balance_history", "journal"):
                self.db.execute(f"DELETE FROM {table} WHERE account=?", (self.account,))
            self.db.execute("UPDATE accounts SET starting_cash=?, cash=?, realized_pnl=0, commissions=0 WHERE name=?",
                            (cash, cash, self.account))
        order_log.info("[%s] ACCOUNT RESET starting_cash=%.2f", self.account, cash)
        self._emit("account", {"action": "reset"})

    # ================================================================ queries
    def get_order(self, order_id: int) -> Order:
        row = self.db.one("SELECT * FROM orders WHERE id=? AND account=?", (order_id, self.account))
        if not row:
            raise KeyError(f"order {order_id} not found")
        return Order.from_row(row)

    def get_orders(self, status: str | None = None, symbol: str | None = None, limit: int = 500) -> list[Order]:
        sql = "SELECT * FROM orders WHERE account=?"
        params: list = [self.account]
        if status == "open":
            sql += f" AND status IN ({','.join('?' * len(OPEN_STATUSES))})"
            params += list(OPEN_STATUSES)
        elif status:
            sql += " AND status=?"
            params.append(status)
        if symbol:
            sql += " AND symbol=?"
            params.append(symbol.upper())
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return [Order.from_row(r) for r in self.db.query(sql, params)]

    def get_fills(self, symbol: str | None = None, limit: int = 2000) -> list[dict]:
        sql = "SELECT * FROM fills WHERE account=?"
        params: list = [self.account]
        if symbol:
            sql += " AND symbol=?"
            params.append(symbol.upper())
        return self.db.query(sql + " ORDER BY id DESC LIMIT ?", params + [limit])

    def _position_row(self, symbol: str) -> dict | None:
        return self.db.one("SELECT * FROM positions WHERE account=? AND symbol=?", (self.account, symbol))

    def get_positions(self, with_prices: bool = True) -> list[Position]:
        rows = self.db.query("SELECT * FROM positions WHERE account=? AND qty > ? ORDER BY symbol",
                             (self.account, EPS))
        quotes: dict[str, Quote] = {}
        if with_prices and rows:
            try:
                quotes = self.md.get_quotes([r["symbol"] for r in rows])
            except Exception:
                log.exception("quote refresh failed")
        out = []
        for r in rows:
            q = quotes.get(r["symbol"])
            out.append(Position(symbol=r["symbol"], qty=r["qty"], avg_cost=r["avg_cost"],
                                realized_pnl=r["realized_pnl"], opened_at=r["opened_at"],
                                last_price=q.last if q else None, day_change_pct=q.change_pct if q else None))
        return out

    def _reserved_cash(self, exclude_id: int | None = None) -> float:
        total = 0.0
        for o in self.get_orders("open"):
            if o.side != Side.BUY.value or o.id == exclude_id:
                continue
            ref = o.limit_price or o.stop_price
            if not ref:
                try:
                    ref = self.md.get_quote(o.symbol).last * (1 + self.costs.spread_bps / 1e4)
                except Exception:
                    ref = o.avg_fill_price or 0.0
            total += o.remaining * ref + self.costs.commission(o.remaining, ref)
        return total

    def _reserved_shares(self, symbol: str, exclude_id: int | None = None) -> float:
        return sum(o.remaining for o in self.get_orders("open", symbol=symbol)
                   if o.side == Side.SELL.value and o.id != exclude_id)

    def get_balance(self) -> Balance:
        acct = self._acct()
        positions = self.get_positions()
        mv = sum((p.market_value if p.market_value is not None else p.cost_basis) for p in positions)
        upnl = sum((p.unrealized_pnl or 0.0) for p in positions)
        return Balance(account=self.account, starting_cash=acct.get("starting_cash", 0.0), cash=acct.get("cash", 0.0),
                       reserved_cash=self._reserved_cash(), market_value=mv,
                       realized_pnl=acct.get("realized_pnl", 0.0), unrealized_pnl=upnl,
                       commissions=acct.get("commissions", 0.0))

    def snapshot_balance(self) -> dict:
        b = self.get_balance()
        self.db.execute("INSERT OR REPLACE INTO balance_history(account, ts, cash, market_value, equity) VALUES(?,?,?,?,?)",
                        (self.account, self._now(), b.cash, b.market_value, b.equity))
        return b.as_dict()

    def balance_history(self) -> list[dict]:
        return self.db.query("SELECT ts, cash, market_value, equity FROM balance_history WHERE account=? ORDER BY ts",
                             (self.account,))

    # ================================================================= orders
    def place_order(self, symbol, side, qty, order_type="market", limit_price=None, stop_price=None,
                    tif="day", note=None, setup=None) -> Order:
        symbol = str(symbol).upper().strip()
        try:
            side_v = Side(str(side).lower()).value
            type_v = OrderType(str(order_type).lower()).value
        except ValueError as exc:
            raise OrderError(str(exc)) from exc
        qty = float(qty)
        if not symbol:
            raise OrderError("symbol is required")
        if qty <= 0 or math.isnan(qty):
            raise OrderError("quantity must be positive")
        limit_price = float(limit_price) if limit_price not in (None, "") else None
        stop_price = float(stop_price) if stop_price not in (None, "") else None
        if type_v in ("limit", "stop_limit") and not (limit_price and limit_price > 0):
            raise OrderError(f"{type_v} orders need a positive limit price")
        if type_v in ("stop", "stop_limit") and not (stop_price and stop_price > 0):
            raise OrderError(f"{type_v} orders need a positive stop price")
        tif = (tif or "day").lower()
        if tif not in ("day", "gtc"):
            raise OrderError("time in force must be 'day' or 'gtc'")

        reason = None
        try:
            quote = self.md.get_quote(symbol)
        except Exception as exc:
            quote = None
            reason = f"No price available for {symbol}: {exc}"

        with self._lock:
            if quote is not None:
                if side_v == "sell":
                    pos = self._position_row(symbol)
                    held = pos["qty"] if pos else 0.0
                    avail = held - self._reserved_shares(symbol)
                    if qty > avail + EPS:
                        reason = (f"No shorting in v1: you can sell at most {max(avail, 0):g} {symbol}"
                                  if held > EPS else f"No shorting in v1: you hold no {symbol}")
                else:
                    est, _ = self.costs.execution_price("buy", quote.last, quote.bid, quote.ask, qty)
                    ref = limit_price if type_v in ("limit", "stop_limit") else max(est, stop_price or 0.0)
                    need = qty * ref + self.costs.commission(qty, ref)
                    avail = self._acct()["cash"] - self._reserved_cash()
                    if need > avail + 1e-6:
                        reason = (f"Insufficient cash (no margin in v1): need ${need:,.2f}, "
                                  f"available ${avail:,.2f}")
            status = OrderStatus.REJECTED.value if reason else OrderStatus.PENDING.value
            now = self._now()
            with self.db.transaction():
                cur = self.db.execute(
                    """INSERT INTO orders(account, symbol, side, qty, order_type, limit_price, stop_price, tif,
                       status, created_at, updated_at, note, reject_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (self.account, symbol, side_v, qty, type_v, limit_price, stop_price, tif, status, now, now,
                     note, reason))
                oid = cur.lastrowid
                if note or setup:
                    self.db.execute("INSERT INTO journal(account, order_id, symbol, ts, setup, why) VALUES(?,?,?,?,?,?)",
                                    (self.account, oid, symbol, now, setup, note))
        order_log.info("[%s] ORDER #%s %s %s %g %s lmt=%s stp=%s tif=%s -> %s%s", self.account, oid, side_v.upper(),
                       symbol, qty, type_v, limit_price, stop_price, tif, status.upper(),
                       f" ({reason})" if reason else "")
        self._emit("order", {"id": oid, "status": status, "symbol": symbol, "reason": reason})
        if not reason:
            self._try_fill(oid)
        return self.get_order(oid)

    def cancel_order(self, order_id: int) -> Order:
        with self._lock:
            o = self.get_order(order_id)
            if not o.is_open:
                raise OrderError(f"order {order_id} is {o.status} and cannot be cancelled")
            self.db.execute("UPDATE orders SET status=?, updated_at=?, status_detail=? WHERE id=?",
                            (OrderStatus.CANCELLED.value, self._now(), "cancelled by user", order_id))
        order_log.info("[%s] CANCEL #%s %s (filled %g of %g)", self.account, order_id, o.symbol, o.filled_qty, o.qty)
        self._emit("order", {"id": order_id, "status": "cancelled", "symbol": o.symbol})
        return self.get_order(order_id)

    def expire_day_orders(self) -> int:
        open_day = [o for o in self.get_orders("open") if o.tif == "day"]
        for o in open_day:
            self.db.execute("UPDATE orders SET status=?, updated_at=?, status_detail=? WHERE id=?",
                            (OrderStatus.EXPIRED.value, self._now(), "day order expired at close", o.id))
            order_log.info("[%s] EXPIRE #%s %s (filled %g of %g)", self.account, o.id, o.symbol, o.filled_qty, o.qty)
            self._emit("order", {"id": o.id, "status": "expired", "symbol": o.symbol})
        return len(open_day)

    def process_open_orders(self) -> int:
        fills = 0
        for o in self.get_orders("open"):
            try:
                if self._try_fill(o.id):
                    fills += 1
            except Exception:
                log.exception("processing order %s failed", o.id)
        return fills

    # ============================================================ fill engine
    def _detail(self, oid: int, text: str) -> None:
        self.db.execute("UPDATE orders SET status_detail=? WHERE id=?", (text, oid))

    def _try_fill(self, order_id: int) -> bool:
        with self._lock:
            o = self.get_order(order_id)
            if not o.is_open:
                return False
            if self.md.is_live and not self.fill_when_closed and not market_is_open(self.md.now()):
                self._detail(o.id, "waiting for US market open")
                return False
            try:
                q = self.md.get_quote(o.symbol)
            except Exception as exc:
                self._detail(o.id, f"no quote: {exc}")
                return False
            last = q.last
            buy = o.side == Side.BUY.value

            if o.order_type in ("stop", "stop_limit") and not o.triggered:
                hit = last >= o.stop_price if buy else last <= o.stop_price
                if not hit:
                    self._detail(o.id, f"stop {o.stop_price:g} not triggered (last {last:.2f})")
                    return False
                self.db.execute("UPDATE orders SET triggered=1 WHERE id=?", (o.id,))
                order_log.info("[%s] TRIGGER #%s %s stop %.4f hit at %.4f", self.account, o.id, o.symbol,
                               o.stop_price, last)

            # liquidity: share of the bar's volume (replay) or of average volume per check (live)
            adv = None
            if q.bar_volume:
                qty = self.costs.fillable_qty(o.remaining, q.bar_volume)
            else:
                adv = self.md.avg_daily_volume(o.symbol)
                qty = o.remaining
                if adv:
                    per_check = adv * self.costs.max_participation * self.check_interval_s / SESSION_SECONDS
                    qty = min(o.remaining, max(1.0, math.floor(per_check)))
            if float(o.qty).is_integer():
                qty = math.floor(qty + EPS)

            price, slip = self.costs.execution_price(o.side, last, q.bid, q.ask, qty, adv)
            if o.order_type in ("limit", "stop_limit"):
                lim = o.limit_price
                if buy:
                    touch = q.ask or last
                    if touch > lim:
                        self._detail(o.id, f"working: limit {lim:g} below ask {touch:.2f}")
                        return False
                    price = min(price, lim)
                else:
                    touch = q.bid or last
                    if touch < lim:
                        self._detail(o.id, f"working: limit {lim:g} above bid {touch:.2f}")
                        return False
                    price = max(price, lim)

            if buy:
                avail = self._acct()["cash"] - self._reserved_cash(exclude_id=o.id)
                comm = self.costs.commission(qty, price)
                if qty * price + comm > avail:
                    afford = max(0.0, (avail - self.costs.commission_min) / price)
                    qty = math.floor(afford) if float(o.qty).is_integer() else afford
                    if qty <= EPS:
                        self._close_unfillable(o, "insufficient cash at fill time (no margin)")
                        return False
            else:
                pos = self._position_row(o.symbol)
                held = pos["qty"] if pos else 0.0
                qty = min(qty, held)
                if qty <= EPS:
                    self._close_unfillable(o, "position no longer held (no shorting)")
                    return False
            if qty <= EPS:
                return False
            self._apply_fill(o, qty, price, slip)
            return True

    def _close_unfillable(self, o: Order, why: str) -> None:
        status = OrderStatus.CANCELLED.value if o.filled_qty > EPS else OrderStatus.REJECTED.value
        self.db.execute("UPDATE orders SET status=?, reject_reason=?, updated_at=? WHERE id=?",
                        (status, why, self._now(), o.id))
        order_log.info("[%s] %s #%s %s: %s", self.account, status.upper(), o.id, o.symbol, why)
        self._emit("order", {"id": o.id, "status": status, "symbol": o.symbol, "reason": why})

    def _apply_fill(self, o: Order, qty: float, price: float, slip: float) -> None:
        ts = self._now()
        comm = self.costs.commission(qty, price)
        buy = o.side == Side.BUY.value
        realized = 0.0
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO fills(order_id, account, symbol, side, qty, price, commission, slippage_cost, ts)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (o.id, self.account, o.symbol, o.side, qty, price, comm, slip * qty, ts))
            pos = self._position_row(o.symbol)
            if buy:
                if pos and pos["qty"] > EPS:
                    new_qty = pos["qty"] + qty
                    avg = (pos["qty"] * pos["avg_cost"] + qty * price + comm) / new_qty
                    self.db.execute("UPDATE positions SET qty=?, avg_cost=? WHERE account=? AND symbol=?",
                                    (new_qty, avg, self.account, o.symbol))
                else:
                    self.db.execute(
                        "INSERT OR REPLACE INTO positions(account, symbol, qty, avg_cost, realized_pnl, opened_at)"
                        " VALUES(?,?,?,?,?,?)",
                        (self.account, o.symbol, qty, (qty * price + comm) / qty,
                         pos["realized_pnl"] if pos else 0.0, ts))
                cash_delta = -(qty * price + comm)
            else:
                realized = (price - pos["avg_cost"]) * qty - comm
                new_qty = pos["qty"] - qty
                self.db.execute("UPDATE positions SET qty=?, realized_pnl=realized_pnl+? WHERE account=? AND symbol=?",
                                (0.0 if new_qty < EPS else new_qty, realized, self.account, o.symbol))
                cash_delta = qty * price - comm
            self.db.execute("UPDATE accounts SET cash=cash+?, realized_pnl=realized_pnl+?, commissions=commissions+?"
                            " WHERE name=?", (cash_delta, realized, comm, self.account))
            new_filled = o.filled_qty + qty
            avg_fill = ((o.avg_fill_price or 0.0) * o.filled_qty + price * qty) / new_filled
            status = OrderStatus.FILLED.value if new_filled >= o.qty - EPS else OrderStatus.PARTIAL.value
            self.db.execute("UPDATE orders SET filled_qty=?, avg_fill_price=?, status=?, updated_at=?, status_detail=?"
                            " WHERE id=?", (new_filled, avg_fill, status, ts, None, o.id))
        order_log.info("[%s] FILL #%s %s %s %g @ %.4f comm=%.2f slip=%.4f/sh realized=%.2f -> %s (%g/%g)",
                       self.account, o.id, o.side.upper(), o.symbol, qty, price, comm, slip, realized,
                       status.upper(), new_filled, o.qty)
        self._emit("fill", {"order_id": o.id, "symbol": o.symbol, "side": o.side, "qty": qty, "price": price,
                            "status": status})
