"""Static charts (PNG, base64) for reports and the morning brief."""
from __future__ import annotations

import base64
import io

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

ORANGE = "#f39c12"
BLUE = "#2f80ed"
GREY = "#8a8f98"


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def price_chart(bars: pd.DataFrame, title: str) -> str | None:
    if bars is None or bars.empty:
        return None
    close = bars["close"]
    fig, (ax, axv) = plt.subplots(2, 1, figsize=(8, 3.6), sharex=True, gridspec_kw={"height_ratios": [4, 1]})
    ax.plot(close.index, close.values, color=BLUE, lw=1.4, label="Close")
    if len(close) >= 50:
        ax.plot(close.index, close.rolling(50).mean(), color=ORANGE, lw=1, label="50d")
    if len(close) >= 200:
        ax.plot(close.index, close.rolling(200).mean(), color=GREY, lw=1, label="200d")
    ax.set_title(title, fontsize=10, loc="left")
    ax.grid(alpha=0.25)
    ax.legend(fontsize=7, frameon=False, loc="upper left")
    axv.bar(bars.index, bars["volume"], color=GREY, width=1.0)
    axv.set_yticks([])
    for a in (ax, axv):
        a.spines[["top", "right"]].set_visible(False)
    fig.autofmt_xdate()
    return _png(fig)


def line_chart(series: dict[str, pd.Series], title: str, pct: bool = False) -> str | None:
    if not series:
        return None
    fig, ax = plt.subplots(figsize=(8, 2.8))
    colors = [BLUE, ORANGE, GREY, "#27ae60", "#c0392b", "#8e44ad"]
    for (name, s), c in zip(series.items(), colors * 3):
        ax.plot(s.index, s.values, lw=1.3, label=name, color=c)
    ax.set_title(title, fontsize=10, loc="left")
    ax.grid(alpha=0.25)
    if pct:
        ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1.0))
    ax.legend(fontsize=7, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.autofmt_xdate()
    return _png(fig)


def bar_chart(labels: list[str], values: list[float], title: str) -> str | None:
    if not labels:
        return None
    fig, ax = plt.subplots(figsize=(8, 2.6))
    ax.bar(labels, values, color=["#27ae60" if v >= 0 else "#c0392b" for v in values])
    ax.set_title(title, fontsize=10, loc="left")
    ax.grid(alpha=0.25, axis="y")
    ax.spines[["top", "right"]].set_visible(False)
    plt.xticks(rotation=45, ha="right", fontsize=7)
    return _png(fig)
