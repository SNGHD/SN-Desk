"""Risk metrics: volatility, beta, max drawdown, Sharpe/Sortino, VaR/CVaR."""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def returns(prices: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    return prices.pct_change(fill_method=None).dropna(how="all")


def annual_vol(r: pd.Series) -> float:
    return float(r.std() * np.sqrt(TRADING_DAYS))


def cagr(prices: pd.Series) -> float:
    p = prices.dropna()
    if len(p) < 2:
        return float("nan")
    years = (p.index[-1] - p.index[0]).days / 365.25
    return float((p.iloc[-1] / p.iloc[0]) ** (1 / years) - 1) if years > 0 else float("nan")


def drawdown(prices: pd.Series) -> pd.Series:
    p = prices.dropna()
    return p / p.cummax() - 1


def max_drawdown(prices: pd.Series) -> dict:
    dd = drawdown(prices)
    if dd.empty:
        return {"max_drawdown": None}
    trough = dd.idxmin()
    peak = prices.loc[:trough].idxmax()
    rec = prices.loc[trough:]
    recovered = rec[rec >= prices.loc[peak]]
    return {"max_drawdown": float(dd.min()), "peak": peak, "trough": trough,
            "recovery": recovered.index[0] if len(recovered) else None,
            "duration_days": int(((recovered.index[0] if len(recovered) else prices.index[-1]) - peak).days)}


def sharpe(r: pd.Series, rf: float = 0.0) -> float:
    ex = r - rf / TRADING_DAYS
    sd = ex.std()
    return float(ex.mean() / sd * np.sqrt(TRADING_DAYS)) if sd else float("nan")


def sortino(r: pd.Series, rf: float = 0.0) -> float:
    ex = r - rf / TRADING_DAYS
    down = ex[ex < 0]
    dd = np.sqrt((down**2).mean()) if len(down) else 0
    return float(ex.mean() / dd * np.sqrt(TRADING_DAYS)) if dd else float("nan")


def beta(r: pd.Series, bench: pd.Series) -> float:
    df = pd.concat([r, bench], axis=1).dropna()
    if len(df) < 10:
        return float("nan")
    cov = np.cov(df.iloc[:, 0], df.iloc[:, 1])
    return float(cov[0, 1] / cov[1, 1]) if cov[1, 1] else float("nan")


def var_cvar(r: pd.Series, level: float = 0.95, horizon_days: int = 1) -> dict:
    """Historical and parametric (normal) VaR/CVaR as positive loss fractions."""
    r = r.dropna()
    if len(r) < 20:
        return {}
    scale = np.sqrt(horizon_days)
    q = np.quantile(r, 1 - level)
    hist_var = -q * scale
    hist_cvar = -r[r <= q].mean() * scale
    from scipy.stats import norm
    z = norm.ppf(1 - level)
    mu, sd = r.mean(), r.std()
    param_var = -(mu + z * sd) * scale
    param_cvar = -(mu - sd * norm.pdf(z) / (1 - level)) * scale
    return {"level": level, "horizon_days": horizon_days, "hist_var": float(hist_var), "hist_cvar": float(hist_cvar),
            "param_var": float(param_var), "param_cvar": float(param_cvar)}


def summary(prices: pd.Series, bench_prices: pd.Series | None = None, rf: float = 0.0) -> dict:
    p = prices.dropna()
    r = returns(p)
    out = {
        "start": p.index[0] if len(p) else None, "end": p.index[-1] if len(p) else None,
        "total_return": float(p.iloc[-1] / p.iloc[0] - 1) if len(p) > 1 else None,
        "cagr": cagr(p), "volatility": annual_vol(r), "sharpe": sharpe(r, rf), "sortino": sortino(r, rf),
        **max_drawdown(p),
    }
    v95 = var_cvar(r, 0.95)
    v99 = var_cvar(r, 0.99)
    out.update({"var95_1d": v95.get("hist_var"), "cvar95_1d": v95.get("hist_cvar"),
                "var99_1d": v99.get("hist_var"), "param_var95_1d": v95.get("param_var")})
    if bench_prices is not None and not bench_prices.empty:
        br = returns(bench_prices.dropna())
        out["beta"] = beta(r, br)
        joined = pd.concat([r, br], axis=1).dropna()
        out["correlation"] = float(joined.corr().iloc[0, 1]) if len(joined) > 5 else None
        b_ann = br.mean() * TRADING_DAYS
        out["alpha"] = float(r.mean() * TRADING_DAYS - (rf + out["beta"] * (b_ann - rf))) if out["beta"] == out["beta"] else None
        active = (r - br).dropna()
        out["tracking_error"] = float(active.std() * np.sqrt(TRADING_DAYS))
        out["information_ratio"] = float(active.mean() * TRADING_DAYS / out["tracking_error"]) if out["tracking_error"] else None
    out["calmar"] = (out["cagr"] / -out["max_drawdown"]) if out.get("max_drawdown") else None
    return out


def rolling_vol(prices: pd.Series, window: int = 21) -> pd.Series:
    return returns(prices).rolling(window).std() * np.sqrt(TRADING_DAYS)
