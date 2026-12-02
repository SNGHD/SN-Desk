"""Alert rules, checked by the scheduler.

kinds:
  price_above / price_below  {"price": 200}
  pct_move                   {"pct": 0.05}        absolute daily move >= 5 %
  insider_buy                {"min_value": 100000} new open-market insider buy (ticker or watchlist)
  cluster_buy                {"min_insiders": 3}   new cluster buy anywhere
  filing                     {"forms": "8-K"}      new SEC filing for the ticker
  news                       {"keyword": "FDA"}    headline containing a keyword
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from ..analytics import insiders as ins
from ..util import iso
from . import notify

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)
KINDS = ["price_above", "price_below", "pct_move", "insider_buy", "cluster_buy", "filing", "news"]


def add(s: "Services", kind: str, symbol: str | None, params: dict, channels: list[str] | None = None,
        once: bool = True) -> int:
    if kind not in KINDS:
        raise ValueError(f"unknown alert kind {kind}; choose from {', '.join(KINDS)}")
    cur = s.db.execute("INSERT INTO alerts(kind, symbol, params, channels, created_at, once) VALUES(?,?,?,?,?,?)",
                       (kind, (symbol or "").upper() or None, json.dumps(params),
                        json.dumps(channels or notify.configured_channels(s)), iso(), 1 if once else 0))
    return int(cur.lastrowid)


def remove(s: "Services", alert_id: int) -> None:
    s.db.execute("DELETE FROM alerts WHERE id=?", (alert_id,))


def list_alerts(s: "Services") -> list[dict]:
    return s.db.query("SELECT * FROM alerts ORDER BY active DESC, id DESC")


def _fire(s: "Services", a: dict, message: str) -> None:
    channels = json.loads(a["channels"] or '["ui"]')
    res = notify.send(s, message, channels, subject=f"SN Desk: {a['kind'].replace('_', ' ')} {a['symbol'] or ''}")
    s.db.execute("INSERT INTO alert_log(alert_id, ts, message, channels, ok) VALUES(?,?,?,?,?)",
                 (a["id"], iso(), message, json.dumps(res), int(all(v == "ok" for v in res.values()))))
    s.db.execute("UPDATE alerts SET last_triggered=?, active=? WHERE id=?",
                 (iso(), 0 if a["once"] else 1, a["id"]))


def check_all(s: "Services") -> int:
    fired = 0
    for a in s.db.query("SELECT * FROM alerts WHERE active=1"):
        try:
            msg = _check(s, a)
        except Exception as exc:
            log.info("alert %s check failed: %s", a["id"], exc)
            continue
        if msg:
            _fire(s, a, msg)
            fired += 1
    return fired


def _check(s: "Services", a: dict) -> str | None:
    p = json.loads(a["params"] or "{}")
    sym = a["symbol"]
    since = a["last_triggered"] or a["created_at"]
    k = a["kind"]
    if k in ("price_above", "price_below", "pct_move"):
        q = s.md.get_quote(sym)
        if k == "price_above" and q.last >= float(p["price"]):
            return f"{sym} at {q.last:.2f} crossed above {p['price']}"
        if k == "price_below" and q.last <= float(p["price"]):
            return f"{sym} at {q.last:.2f} crossed below {p['price']}"
        if k == "pct_move" and q.change_pct is not None and abs(q.change_pct) >= float(p.get("pct", 0.05)):
            return f"{sym} moved {q.change_pct * 100:+.1f}% today (last {q.last:.2f})"
        return None
    if k == "insider_buy":
        tickers = [sym] if sym else s.watchlist()
        rows = s.db.query(
            f"SELECT * FROM insider_tx WHERE code='P' AND noise_reason IS NULL AND value >= ? AND filed_at > ? "
            f"AND ticker IN ({','.join('?' * len(tickers))}) ORDER BY value DESC LIMIT 5",
            [float(p.get("min_value", 100_000)), since, *tickers])
        if rows:
            return "\n".join(f"{r['ticker']}: {r['owner_name']} ({r['role']}) bought ${r['value']:,.0f} on {r['tx_date']}"
                             for r in rows)
        return None
    if k == "cluster_buy":
        df = ins.cluster_buys(s.db, days=7, min_insiders=int(p.get("min_insiders", 3)))
        if df.empty:
            return None
        seen = set(json.loads(s.db.kv_get("alert_clusters_seen", "[]") or "[]"))
        new = df[~df.apply(lambda r: f"{r['ticker']}|{r['first']}" in seen, axis=1)]
        if new.empty:
            return None
        seen |= {f"{r['ticker']}|{r['first']}" for _, r in new.iterrows()}
        s.db.kv_set("alert_clusters_seen", json.dumps(sorted(seen)))
        return "\n".join(f"{r['ticker']}: {r['insiders']} insiders bought ${r['total_value']:,.0f} ({r['first']}..{r['last']})"
                         for _, r in new.head(5).iterrows())
    if k == "filing":
        forms = {f.strip() for f in str(p.get("forms", "8-K")).split(",")}
        new = [f for f in s.edgar.recent_filings(sym, forms, limit=5) if (f["accepted"] or f["filed"]) > since]
        if new:
            return "\n".join(f"{sym} filed {f['form']} {f.get('items') or ''}: {f['url']}" for f in new)
        return None
    if k == "news":
        kw = str(p.get("keyword", "")).lower()
        sql = "SELECT * FROM news WHERE ts > ? AND lower(headline) LIKE ?"
        params = [since, f"%{kw}%"]
        if sym:
            sql += " AND ticker=?"
            params.append(sym)
        rows = s.db.query(sql + " ORDER BY ts DESC LIMIT 5", params)
        if rows:
            return "\n".join(f"{r['ticker'] or ''} {r['headline']} {r['url'] or ''}" for r in rows)
    return None
