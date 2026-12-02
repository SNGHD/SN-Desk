"""Command line parser (terminal-style mnemonics).

    AAPL               -> make AAPL the active ticker (all linked panels update)
    AAPL GP 5Y         -> price chart panel, 5-year range
    SPY REPORT         -> report panel for SPY
    INSIDERS           -> insider panel for the active ticker
    BUY 100 AAPL LMT 180 GTC breakout over 175
    CANCEL 12 · WATCH ADD NVDA · LAYOUT SAVE morning · RESET PAPER 100000
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..plugins import ACTIONS, COMMANDS, PANELS
from ..util import is_ticker

if TYPE_CHECKING:
    from ..services import Services

NOISE = {"US", "EQUITY", "EQ", "<GO>", "GO", "<EQUITY>", "INDEX", "CURNCY", "COMDTY"}
ORDER_WORDS = {"MKT": "market", "MARKET": "market", "LMT": "limit", "LIMIT": "limit", "STP": "stop", "STOP": "stop",
               "STPLMT": "stop_limit", "STOPLIMIT": "stop_limit", "SL": "stop_limit"}


def _num(tok: str) -> float | None:
    try:
        return float(tok.replace(",", ""))
    except ValueError:
        return None


def parse_order(tokens: list[str], active: str | None) -> dict:
    side = tokens[0].lower()
    rest = tokens[1:]
    qty = sym = None
    order_type, limit, stop, tif = "market", None, None, "day"
    i = 0
    note_tokens: list[str] = []
    type_set = False
    while i < len(rest):
        t = rest[i]
        u = t.upper()
        if note_tokens:  # everything after the first free-text word is the journal note
            note_tokens.append(t)
        elif u in ORDER_WORDS and not type_set:
            order_type = ORDER_WORDS[u]
            type_set = True
            if order_type == "limit" and i + 1 < len(rest) and _num(rest[i + 1]) is not None:
                limit = _num(rest[i + 1])
                i += 1
            elif order_type == "stop" and i + 1 < len(rest) and _num(rest[i + 1]) is not None:
                stop = _num(rest[i + 1])
                i += 1
            elif order_type == "stop_limit":
                if i + 1 < len(rest) and _num(rest[i + 1]) is not None:
                    stop = _num(rest[i + 1])
                    i += 1
                if i + 1 < len(rest) and _num(rest[i + 1]) is not None:
                    limit = _num(rest[i + 1])
                    i += 1
        elif u in ("GTC", "DAY"):
            tif = u.lower()
        elif u == "@" and i + 1 < len(rest) and _num(rest[i + 1]) is not None:
            order_type, limit = "limit", _num(rest[i + 1])
            i += 1
        elif qty is None and _num(t) is not None:
            qty = _num(t)
        elif sym is None and is_ticker(u) and not note_tokens:
            sym = u
        else:
            note_tokens.append(t)
        i += 1
    return {"symbol": sym or active, "side": side, "qty": qty, "order_type": order_type, "limit_price": limit,
            "stop_price": stop, "tif": tif, "note": " ".join(note_tokens) or None}


def parse(s: "Services", q: str, active: str | None = None) -> dict:
    raw = [t for t in re.split(r"\s+", q.strip()) if t]
    if not raw:
        return {"action": "none"}
    toks = [t for t in raw if t.upper() not in NOISE] or raw
    up = [t.upper() for t in toks]
    head = up[0]

    if head in ("BUY", "SELL", "B", "S") and len(toks) > 1:
        toks[0] = "buy" if head in ("BUY", "B") else "sell"
        order = parse_order(toks, active)
        if not order["symbol"] or not order["qty"]:
            return {"action": "message", "ok": False,
                    "message": "Order syntax: BUY 100 AAPL [LMT 180 | STP 170 | STPLMT 170 169] [GTC] [why…]"}
        return {"action": "do", "name": "order", "payload": order}
    if head == "CANCEL" and len(up) > 1 and up[1].isdigit():
        return {"action": "do", "name": "cancel", "payload": {"id": int(up[1])}}
    if head == "WATCH" and len(up) > 2:
        name = "watch_add" if up[1] in ("ADD", "+") else "watch_remove"
        return {"action": "do", "name": name, "payload": {"symbol": up[2]}}
    if head == "LAYOUT" and len(up) > 1:
        return {"action": "layout", "op": up[1].lower(), "name": " ".join(toks[2:]) or "default"}
    if head == "RESET" and len(up) > 1 and up[1] == "PAPER":
        cash = _num(up[2]) if len(up) > 2 else None
        return {"action": "do", "name": "account_reset", "payload": {"starting_cash": cash}, "confirm":
                "Reset the paper account? All paper orders, positions and journal entries are deleted."}
    if head in ("CLOSE", "CLS") and len(up) > 1:
        return {"action": "do", "name": "close_position", "payload": {"symbol": up[1]}}

    # <FUNCTION> [args]  (uses the active ticker if the panel needs one)
    if head in COMMANDS:
        pid = COMMANDS[head]
        spec = PANELS[pid]
        args = toks[1:]
        ticker = active if spec.needs_ticker or pid in ("ai", "ticket", "report") else None
        # "INSIDERS NVDA" also works
        if args and spec.needs_ticker and is_ticker(args[0]) and args[0].upper() not in COMMANDS and len(args[0]) <= 6 \
                and pid not in ("screener", "ai", "compare"):
            ticker, args = args[0].upper(), args[1:]
        return {"action": "open", "panel": pid, "ticker": ticker, "args": args}

    # <TICKER> <FUNCTION> [args]
    if len(up) >= 2 and up[1] in COMMANDS and is_ticker(up[0]):
        pid = COMMANDS[up[1]]
        return {"action": "open", "panel": pid, "ticker": up[0], "args": toks[2:]}

    if len(up) == 1 and is_ticker(head):
        return {"action": "ticker", "ticker": head}
    if head.lower() in ACTIONS:
        return {"action": "message", "ok": False, "message": f"'{head}' is an action used by panel forms."}
    return {"action": "message", "ok": False, "message": f"Unknown command '{q}'. Type HELP for the list."}


def completions(prefix: str) -> list[str]:
    p = prefix.upper()
    words = sorted(set(COMMANDS) | {"BUY", "SELL", "CANCEL", "WATCH", "LAYOUT", "RESET", "CLOSE"})
    return [w for w in words if w.startswith(p)][:20]
