"""Walk-forward testing: optimise parameters on a training window, then trade the
next (unseen) window with them; roll forward and chain the out-of-sample results."""
from __future__ import annotations

import itertools
from typing import Callable

import pandas as pd

from ..analytics import risk
from .engine import BacktestEngine, Strategy


def grid(param_grid: dict[str, list]) -> list[dict]:
    keys = list(param_grid)
    return [dict(zip(keys, combo)) for combo in itertools.product(*param_grid.values())]


def walk_forward(make_engine: Callable[[pd.Timestamp, pd.Timestamp], BacktestEngine], strategy_cls: type[Strategy],
                 param_grid: dict[str, list], start: str, end: str, train_days: int = 504, test_days: int = 126,
                 metric: str = "sharpe") -> dict:
    start_ts, end_ts = pd.Timestamp(start), pd.Timestamp(end)
    folds, oos_returns = [], []
    t0 = start_ts
    while True:
        train_end = t0 + pd.Timedelta(days=int(train_days * 365 / 252))
        test_end = min(train_end + pd.Timedelta(days=int(test_days * 365 / 252)), end_ts)
        if train_end >= end_ts or (test_end - train_end).days < 30:
            break
        best, best_score = None, -float("inf")
        for params in grid(param_grid):
            res = make_engine(t0, train_end).run(strategy_cls(**params))
            score = res.metrics.get(metric)
            if score is not None and score == score and score > best_score:
                best, best_score = params, score
        if best is None:
            break
        test = make_engine(train_end, test_end).run(strategy_cls(**best))
        oos_returns.append(test.equity.pct_change().dropna())
        folds.append({"train_start": t0.date().isoformat(), "train_end": train_end.date().isoformat(),
                      "test_end": test_end.date().isoformat(), "params": best, "train_" + metric: best_score,
                      "test_return": test.metrics.get("total_return"), "test_sharpe": test.metrics.get("sharpe"),
                      "test_max_dd": test.metrics.get("max_drawdown")})
        t0 = t0 + pd.Timedelta(days=int(test_days * 365 / 252))
        if test_end >= end_ts:
            break
    if not oos_returns:
        return {"folds": pd.DataFrame(folds), "equity": pd.Series(dtype=float), "metrics": {}}
    r = pd.concat(oos_returns)
    r = r[~r.index.duplicated(keep="first")].sort_index()
    equity = (1 + r).cumprod() * 100_000
    return {"folds": pd.DataFrame(folds), "equity": equity, "metrics": risk.summary(equity)}
