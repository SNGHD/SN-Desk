"""Example plugin - copy this file to make your own panel.

Every .py file in this folder is loaded when SN Desk starts. A panel is a
function decorated with @panel that returns a view built from the helpers in
sndesk.view. Its commands appear on the command line automatically:

    AAPL SEASON        -> this panel for AAPL
"""
import pandas as pd

from sndesk import view as v
from sndesk.plugins import action, panel


@panel("seasonality", "Seasonality", commands=["SEASON", "SEAS"], needs_ticker=True, size="m", category="Plugins",
       help="Average return by calendar month (example plugin)")
def seasonality(ctx):
    t = ctx.ticker
    bars = ctx.s.md.get_bars(t, period="10y")
    if bars.empty:
        return v.view(f"{t} Seasonality", v.error("No price history."))
    monthly = bars["close"].resample("ME").last().pct_change().dropna()
    by_month = monthly.groupby(monthly.index.month).agg(["mean", "count", lambda s: (s > 0).mean()])
    by_month.columns = ["avg", "years", "hit_rate"]
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    rows = pd.DataFrame({"month": [names[m - 1] for m in by_month.index], "avg_return": by_month["avg"].values,
                         "up_years": by_month["hit_rate"].values, "years": by_month["years"].values})
    return v.view(f"{t} Seasonality (10y)",
                  v.bar_chart(list(rows["month"]), list(rows["avg_return"]), title="Average monthly return", y_fmt="pct"),
                  v.table(rows, [("month", "Month", "text"), ("avg_return", "Avg", "chg"), ("up_years", "% up", "pct"),
                                 ("years", "Years", "int")]),
                  v.buttons([{"label": "Add to watchlist", "action": "example_watch", "payload": {"symbol": t}}]),
                  ticker=t, source="example plugin")


@action("example_watch")
def example_watch(services, payload):
    services.db.execute("INSERT OR IGNORE INTO watchlist(symbol, added_at) VALUES(?, datetime('now'))",
                        (payload["symbol"],))
    return {"message": f"{payload['symbol']} added to watchlist", "refresh": ["watchlist"]}
