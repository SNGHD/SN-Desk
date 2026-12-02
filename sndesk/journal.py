"""Trade journal ("why I made this trade") and journal analytics.

Round-trip trades are rebuilt from fills with FIFO lot matching, then joined to
journal entries so performance can be broken down by setup and mistake type.
"""
from __future__ import annotations

from collections import defaultdict, deque

import numpy as np
import pandas as pd

from .db import Database
from .util import iso, parse_dt

MISTAKE_TYPES = ["chased entry", "no stop", "moved stop", "oversized", "sold too early", "held too long",
                 "revenge trade", "ignored plan", "fomo", "news gamble"]


class Journal:
    def __init__(self, db: Database, account: str = "paper"):
        self.db = db
        self.account = account

    def add(self, symbol: str | None, why: str, setup: str | None = None, order_id: int | None = None,
            mistakes: str | None = None, tags: str | None = None, rating: int | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO journal(account, order_id, symbol, ts, setup, why, mistakes, tags, rating)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (self.account, order_id, (symbol or "").upper() or None, iso(), setup, why, mistakes, tags, rating))
        return int(cur.lastrowid)

    def update(self, entry_id: int, **fields) -> None:
        allowed = {"setup", "why", "mistakes", "tags", "rating", "review", "symbol"}
        sets = {k: v for k, v in fields.items() if k in allowed}
        if not sets:
            return
        cols = ", ".join(f"{k}=?" for k in sets)
        self.db.execute(f"UPDATE journal SET {cols} WHERE id=? AND account=?", (*sets.values(), entry_id, self.account))

    def entries(self, symbol: str | None = None, limit: int = 500) -> list[dict]:
        sql = """SELECT j.*, o.side, o.qty, o.status, o.avg_fill_price FROM journal j
                 LEFT JOIN orders o ON o.id = j.order_id WHERE j.account=?"""
        params: list = [self.account]
        if symbol:
            sql += " AND j.symbol=?"
            params.append(symbol.upper())
        return self.db.query(sql + " ORDER BY j.id DESC LIMIT ?", params + [limit])

    # ------------------------------------------------------------- analytics
    def round_trips(self) -> pd.DataFrame:
        fills = self.db.query("SELECT * FROM fills WHERE account=? ORDER BY ts, id", (self.account,))
        lots: dict[str, deque] = defaultdict(deque)
        trips = []
        for f in fills:
            if f["side"] == "buy":
                lots[f["symbol"]].append({"qty": f["qty"], "price": f["price"], "comm_ps": f["commission"] / f["qty"],
                                          "ts": f["ts"], "order_id": f["order_id"]})
                continue
            remaining = f["qty"]
            exit_comm_ps = f["commission"] / f["qty"]
            while remaining > 1e-9 and lots[f["symbol"]]:
                lot = lots[f["symbol"]][0]
                q = min(remaining, lot["qty"])
                pnl = (f["price"] - lot["price"]) * q - (lot["comm_ps"] + exit_comm_ps) * q
                entry_ts, exit_ts = parse_dt(lot["ts"]), parse_dt(f["ts"])
                trips.append({
                    "symbol": f["symbol"], "qty": q, "entry_price": lot["price"], "exit_price": f["price"],
                    "entry_ts": lot["ts"], "exit_ts": f["ts"], "pnl": pnl,
                    "return_pct": (f["price"] / lot["price"] - 1) if lot["price"] else None,
                    "hold_days": (exit_ts - entry_ts).total_seconds() / 86400 if entry_ts and exit_ts else None,
                    "entry_order_id": lot["order_id"], "exit_order_id": f["order_id"],
                })
                lot["qty"] -= q
                remaining -= q
                if lot["qty"] <= 1e-9:
                    lots[f["symbol"]].popleft()
        df = pd.DataFrame(trips)
        if df.empty:
            return df
        notes = self.db.df("SELECT order_id, setup, mistakes, tags FROM journal WHERE account=? AND order_id IS NOT NULL",
                           (self.account,))
        if not notes.empty:
            notes = notes.groupby("order_id").agg(lambda s: ", ".join(x for x in s.dropna().astype(str) if x)).reset_index()
            entry = notes.rename(columns={"order_id": "entry_order_id", "setup": "setup",
                                          "mistakes": "entry_mistakes", "tags": "entry_tags"})
            exit_ = notes.rename(columns={"order_id": "exit_order_id", "setup": "exit_setup",
                                          "mistakes": "exit_mistakes", "tags": "exit_tags"})
            df = df.merge(entry, on="entry_order_id", how="left").merge(exit_, on="exit_order_id", how="left")
            df["mistakes"] = (df["entry_mistakes"].fillna("") + ", " + df["exit_mistakes"].fillna("")).str.strip(", ")
        else:
            df["setup"] = None
            df["mistakes"] = ""
        df["setup"] = df["setup"].replace("", np.nan).fillna("(none)")
        df["win"] = df["pnl"] > 0
        return df

    @staticmethod
    def _stats(df: pd.DataFrame) -> dict:
        if df.empty:
            return {"trades": 0}
        wins = df[df["pnl"] > 0]["pnl"]
        losses = df[df["pnl"] <= 0]["pnl"]
        avg_win = float(wins.mean()) if len(wins) else 0.0
        avg_loss = float(losses.mean()) if len(losses) else 0.0
        gross_loss = -float(losses.sum())
        return {
            "trades": int(len(df)),
            "win_rate": float(len(wins) / len(df)),
            "avg_win": avg_win,
            "avg_loss": avg_loss,
            "payoff_ratio": (avg_win / -avg_loss) if avg_loss else None,
            "expectancy": float(df["pnl"].mean()),
            "profit_factor": (float(wins.sum()) / gross_loss) if gross_loss else None,
            "total_pnl": float(df["pnl"].sum()),
            "avg_hold_days": float(df["hold_days"].mean()) if df["hold_days"].notna().any() else None,
            "best": float(df["pnl"].max()),
            "worst": float(df["pnl"].min()),
        }

    def analytics(self) -> dict:
        df = self.round_trips()
        out = {"overall": self._stats(df), "by_setup": [], "by_mistake": [], "by_symbol": [], "trips": df}
        if df.empty:
            return out
        for key, col in (("by_setup", "setup"), ("by_symbol", "symbol")):
            out[key] = [{col: k, **self._stats(g)} for k, g in df.groupby(col)]
        exploded = df.assign(mistake=df["mistakes"].fillna("").str.split(r"\s*,\s*")).explode("mistake")
        exploded = exploded[exploded["mistake"].fillna("") != ""]
        out["by_mistake"] = [{"mistake": k, **self._stats(g)} for k, g in exploded.groupby("mistake")]
        return out
