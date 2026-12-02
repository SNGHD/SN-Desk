"""View builders. Panels return a "view": a title plus a list of blocks that the
browser renders generically (key/value grids, tables, charts, heatmaps, graphs,
forms). A new panel therefore needs no JavaScript at all.

Column formats understood by the browser:
  num, int, money, big, pct (fraction -> %), chg (coloured signed %), date,
  datetime, ticker (click to link panels), link, text, bool
"""
from __future__ import annotations

from typing import Any, Iterable

import pandas as pd

from .util import jsonable

TICKER_COLS = {"ticker", "symbol", "issuer_ticker"}
DEMO_SOURCE: str | None = None  # set in demo mode so no panel names a real data source for invented numbers


def view(title: str, *blocks: dict | None, source: str | None = None, asof: Any = None,
         note: str | None = None, ticker: str | None = None) -> dict:
    if DEMO_SOURCE:
        source, note = DEMO_SOURCE, None
    return {"title": title, "ticker": ticker, "blocks": [b for b in blocks if b],
            "meta": {"source": source, "asof": jsonable(asof), "note": note}}


def kv(items: Iterable[tuple[str, Any]] | dict, title: str | None = None, fmts: dict | None = None,
       cols: int = 2) -> dict:
    pairs = list(items.items()) if isinstance(items, dict) else list(items)
    fmts = fmts or {}
    return {"type": "kv", "title": title, "cols": cols,
            "items": [{"k": k, "v": jsonable(v), "fmt": fmts.get(k)} for k, v in pairs]}


def _infer_fmt(name: str, series: pd.Series | None) -> str:
    n = name.lower()
    if n in TICKER_COLS:
        return "ticker"
    if n in ("url", "link"):
        return "link"
    if series is None:
        return "text"
    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_datetime64_any_dtype(series):
        return "date"
    if pd.api.types.is_numeric_dtype(series):
        if n.endswith(("_pct", "pct", "return", "change")) or n in ("weight", "win_rate", "yield"):
            return "pct"
        if n in ("value", "market_value", "pnl", "realized_pnl", "unrealized_pnl", "cash", "equity") or n.endswith("_value"):
            return "money"
        if pd.api.types.is_integer_dtype(series):
            return "int"
        return "num"
    return "text"


def table(data: pd.DataFrame | list[dict] | None, columns: list | None = None, title: str | None = None,
          fmts: dict | None = None, labels: dict | None = None, max_rows: int = 500,
          sort: str | None = None, empty: str = "No rows.", dense: bool = True) -> dict:
    """``columns`` may list keys or (key, label, fmt) tuples."""
    df = data if isinstance(data, pd.DataFrame) else pd.DataFrame(data or [])
    fmts = fmts or {}
    labels = labels or {}
    cols: list[dict] = []
    if columns:
        for c in columns:
            if isinstance(c, (tuple, list)):
                key, label, fmt = (list(c) + [None, None])[:3]
            else:
                key, label, fmt = c, None, None
            ser = df[key] if key in df.columns else None
            cols.append({"key": key, "label": label or labels.get(key) or key.replace("_", " ").title(),
                         "fmt": fmt or fmts.get(key) or _infer_fmt(key, ser)})
    else:
        for key in df.columns:
            if str(key).startswith("_"):
                continue
            cols.append({"key": key, "label": labels.get(key) or str(key).replace("_", " ").title(),
                         "fmt": fmts.get(key) or _infer_fmt(str(key), df[key])})
    truncated = len(df) > max_rows
    rows = jsonable(df.head(max_rows).to_dict(orient="records")) if not df.empty else []
    return {"type": "table", "title": title, "columns": cols, "rows": rows, "truncated": truncated,
            "total": int(len(df)), "sort": sort, "empty": empty, "dense": dense}


def line_chart(series: dict[str, pd.Series] | pd.DataFrame, title: str | None = None, y_fmt: str = "num",
               height: int = 220, log: bool = False, area: bool = False, zero_line: bool = False) -> dict:
    if isinstance(series, pd.DataFrame):
        series = {c: series[c] for c in series.columns}
    out = []
    for name, s in series.items():
        s = s.dropna()
        out.append({"name": str(name), "data": [[jsonable(i), jsonable(v)] for i, v in s.items()]})
    return {"type": "chart", "kind": "line", "title": title, "series": out, "y_fmt": y_fmt, "height": height,
            "log": log, "area": area, "zero_line": zero_line}


def bar_chart(labels: list, values: list, title: str | None = None, y_fmt: str = "num", height: int = 200,
              colors: str = "sign") -> dict:
    return {"type": "chart", "kind": "bar", "title": title, "labels": jsonable(labels), "values": jsonable(values),
            "y_fmt": y_fmt, "height": height, "colors": colors}


def candles(df: pd.DataFrame, title: str | None = None, overlays: dict[str, pd.Series] | None = None,
            height: int = 300, volume: bool = True, markers: list[dict] | None = None) -> dict:
    df = df.dropna(subset=["close"])
    data = [[jsonable(ts), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]),
             float(r.get("volume") or 0)] for ts, r in df.iterrows()]
    ov = []
    for name, s in (overlays or {}).items():
        ov.append({"name": name, "data": [[jsonable(i), jsonable(v)] for i, v in s.dropna().items()]})
    return {"type": "chart", "kind": "candle", "title": title, "data": data, "overlays": ov, "height": height,
            "volume": volume, "markers": jsonable(markers or [])}


def heatmap(cells: list[dict], title: str | None = None, value_fmt: str = "chg", scale: float = 0.03) -> dict:
    """cells: {label, value, sub?, ticker?, size?}"""
    return {"type": "heatmap", "title": title, "cells": jsonable(cells), "fmt": value_fmt, "scale": scale}


def matrix(df: pd.DataFrame, title: str | None = None, fmt: str = "num", diverging: bool = True) -> dict:
    return {"type": "matrix", "title": title, "rows": [str(i) for i in df.index], "cols": [str(c) for c in df.columns],
            "values": jsonable(df.values.tolist()), "fmt": fmt, "diverging": diverging}


def graph(nodes: list[dict], edges: list[dict], title: str | None = None, center: str | None = None) -> dict:
    """nodes: {id, label, group}; edges: {source, target, label}"""
    return {"type": "graph", "title": title, "nodes": jsonable(nodes), "edges": jsonable(edges), "center": center}


def text(body: str, title: str | None = None, cls: str | None = None, markdown: bool = False) -> dict:
    return {"type": "text", "title": title, "text": body, "cls": cls, "markdown": markdown}


def error(message: str, hint: str | None = None) -> dict:
    return {"type": "text", "cls": "error", "text": message + (f"\n{hint}" if hint else "")}


def notice(message: str) -> dict:
    return {"type": "text", "cls": "notice", "text": message}


def form(action: str, fields: list[dict], submit: str = "Submit", title: str | None = None,
         inline: bool = False, extra: dict | None = None) -> dict:
    """fields: {name, label, type: text|number|select|textarea|date|checkbox, options, value, placeholder, step}
    Submitting POSTs the field values (plus ``extra``) as JSON to /api/action/<action>."""
    return {"type": "form", "action": action, "fields": jsonable(fields), "submit": submit, "title": title,
            "inline": inline, "extra": jsonable(extra or {})}


def buttons(items: list[dict], title: str | None = None) -> dict:
    """items: {label, action, payload, confirm?}  or  {label, command}"""
    return {"type": "buttons", "title": title, "items": jsonable(items)}


def link(url: str, label: str) -> dict:
    return {"type": "link", "url": url, "label": label}


def html(markup: str, title: str | None = None) -> dict:
    """Only for markup generated by this app (never pass untrusted HTML)."""
    return {"type": "html", "title": title, "html": markup}


def row(*blocks: dict | None) -> dict:
    """Lay blocks out side by side."""
    return {"type": "row", "blocks": [b for b in blocks if b]}
