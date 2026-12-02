"""Portfolio analytics: correlation matrix, risk attribution, optimization, factor analysis, stress tests."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from ..marketdata.base import MarketData
from ..universe import FACTOR_ETFS
from .risk import TRADING_DAYS

# Historical stress windows (peak -> trough of the S&P 500 unless noted)
SCENARIOS = {
    "2008 financial crisis": ("2007-10-09", "2009-03-09"),
    "Lehman month (Sep-Oct 2008)": ("2008-09-12", "2008-10-10"),
    "2011 US downgrade": ("2011-07-22", "2011-08-08"),
    "2015-16 China/oil": ("2015-11-03", "2016-02-11"),
    "Volmageddon (Feb 2018)": ("2018-01-26", "2018-02-08"),
    "Q4 2018 selloff": ("2018-09-20", "2018-12-24"),
    "COVID crash (2020)": ("2020-02-19", "2020-03-23"),
    "2022 rate shock": ("2022-01-03", "2022-10-12"),
    "SVB / regional banks (2023)": ("2023-03-08", "2023-03-13"),
    "Aug 2024 yen carry unwind": ("2024-07-16", "2024-08-05"),
    "Apr 2025 tariff shock": ("2025-04-02", "2025-04-08"),
}
PROXY_FOR_MISSING = "SPY"


def weights_from_positions(positions: list) -> pd.Series:
    vals = {p.symbol: (p.market_value if p.market_value is not None else p.cost_basis) for p in positions}
    s = pd.Series(vals, dtype=float)
    return s / s.sum() if s.sum() else s


def correlation(prices: pd.DataFrame) -> pd.DataFrame:
    return prices.pct_change(fill_method=None).dropna(how="all").corr()


def risk_attribution(prices: pd.DataFrame, weights: pd.Series) -> pd.DataFrame:
    rets = prices[weights.index].pct_change(fill_method=None).dropna()
    cov = rets.cov() * TRADING_DAYS
    w = weights.values
    port_var = float(w @ cov.values @ w)
    port_vol = np.sqrt(port_var)
    mrc = cov.values @ w / port_vol if port_vol else np.zeros_like(w)
    contrib = w * mrc
    return pd.DataFrame({"ticker": weights.index, "weight": w, "volatility": np.sqrt(np.diag(cov.values)),
                         "marginal_risk": mrc, "risk_contribution": contrib,
                         "pct_of_risk": contrib / port_vol if port_vol else 0}).assign(portfolio_vol=port_vol)


def optimize(prices: pd.DataFrame, method: str = "max_sharpe", rf: float = 0.0, max_weight: float = 0.4) -> dict:
    """Long-only, fully invested. method: max_sharpe | min_variance | risk_parity."""
    rets = prices.pct_change(fill_method=None).dropna()
    mu = rets.mean().values * TRADING_DAYS
    cov = rets.cov().values * TRADING_DAYS
    n = len(mu)
    if n == 0:
        return {}
    max_weight = max(max_weight, 1.0 / n)
    x0 = np.full(n, 1 / n)
    bounds = [(0.0, max_weight)] * n
    cons = [{"type": "eq", "fun": lambda w: w.sum() - 1}]

    def vol(w):
        return np.sqrt(max(w @ cov @ w, 1e-16))

    if method == "min_variance":
        obj = lambda w: w @ cov @ w  # noqa: E731
    elif method == "risk_parity":
        def obj(w):
            rc = w * (cov @ w) / vol(w)
            return float(((rc - rc.mean()) ** 2).sum()) * 1e4
    else:
        obj = lambda w: -((w @ mu - rf) / vol(w))  # noqa: E731
    res = minimize(obj, x0, method="SLSQP", bounds=bounds, constraints=cons, options={"maxiter": 500})
    w = np.clip(res.x, 0, None)
    w = w / w.sum()
    return {"method": method, "weights": pd.Series(w, index=prices.columns), "expected_return": float(w @ mu),
            "volatility": float(vol(w)), "sharpe": float((w @ mu - rf) / vol(w)), "success": bool(res.success)}


def efficient_frontier(prices: pd.DataFrame, points: int = 20, max_weight: float = 1.0) -> pd.DataFrame:
    rets = prices.pct_change(fill_method=None).dropna()
    mu = rets.mean().values * TRADING_DAYS
    cov = rets.cov().values * TRADING_DAYS
    n = len(mu)
    out = []
    for target in np.linspace(mu.min(), mu.max(), points):
        cons = [{"type": "eq", "fun": lambda w: w.sum() - 1},
                {"type": "eq", "fun": lambda w, t=target: w @ mu - t}]
        res = minimize(lambda w: w @ cov @ w, np.full(n, 1 / n), method="SLSQP",
                       bounds=[(0, max_weight)] * n, constraints=cons)
        if res.success:
            out.append({"return": float(target), "volatility": float(np.sqrt(res.x @ cov @ res.x))})
    return pd.DataFrame(out)


def factor_returns(md: MarketData, period: str = "3y") -> pd.DataFrame:
    syms = sorted({s for v in FACTOR_ETFS.values() for s in (v if isinstance(v, tuple) else (v,))})
    px = md.get_closes(syms, period=period, field_name="adj_close")
    r = px.pct_change(fill_method=None)
    out = {}
    for name, spec in FACTOR_ETFS.items():
        if isinstance(spec, tuple):
            a, b = spec
            if a in r and b in r:
                out[name] = r[a] - r[b]
        elif spec in r:
            out[name] = r[spec]
    return pd.DataFrame(out).dropna()


def factor_exposures(asset_returns: pd.Series, factors: pd.DataFrame) -> dict:
    """OLS of daily returns on ETF-proxy factors -> betas, t-stats, R^2 and annualised alpha."""
    df = pd.concat([asset_returns.rename("y"), factors], axis=1).dropna()
    if len(df) < 60:
        return {}
    y = df["y"].values
    X = np.column_stack([np.ones(len(df)), df[factors.columns].values])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ coef
    dof = max(1, len(y) - X.shape[1])
    sigma2 = resid @ resid / dof
    cov = sigma2 * np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.diag(cov))
    r2 = 1 - (resid @ resid) / (((y - y.mean()) ** 2).sum())
    rows = [{"factor": f, "beta": coef[i + 1], "t_stat": coef[i + 1] / se[i + 1] if se[i + 1] else None}
            for i, f in enumerate(factors.columns)]
    return {"alpha_annual": float(coef[0] * TRADING_DAYS), "alpha_t": float(coef[0] / se[0]) if se[0] else None,
            "r2": float(r2), "observations": len(y), "exposures": pd.DataFrame(rows)}


def stress_test(md: MarketData, weights: pd.Series, scenarios: dict | None = None,
                portfolio_value: float = 1.0) -> pd.DataFrame:
    """Replay historical windows. Holdings without data in the window use beta x SPY."""
    scenarios = scenarios or SCENARIOS
    syms = list(weights.index)
    px = md.get_closes(sorted(set(syms + [PROXY_FOR_MISSING])), period="max", field_name="adj_close")
    if px.empty:
        return pd.DataFrame()
    rets = px.pct_change(fill_method=None)
    recent = rets.tail(504)
    betas = {}
    for s in syms:
        if s in recent and PROXY_FOR_MISSING in recent:
            d = recent[[s, PROXY_FOR_MISSING]].dropna()
            betas[s] = float(np.cov(d[s], d[PROXY_FOR_MISSING])[0, 1] / d[PROXY_FOR_MISSING].var()) if len(d) > 60 else 1.0
        else:
            betas[s] = 1.0
    rows = []
    for name, (a, b) in scenarios.items():
        start, end = pd.Timestamp(a, tz=px.index.tz), pd.Timestamp(b, tz=px.index.tz)
        window = px[(px.index >= start - pd.Timedelta(days=4)) & (px.index <= end + pd.Timedelta(days=1))]
        if window.empty or PROXY_FOR_MISSING not in window or window[PROXY_FOR_MISSING].dropna().empty:
            continue
        spy = window[PROXY_FOR_MISSING].dropna()
        spy_ret = float(spy.iloc[-1] / spy.iloc[0] - 1)
        port, proxied = 0.0, []
        for s, w in weights.items():
            col = window[s].dropna() if s in window else pd.Series(dtype=float)
            if len(col) >= 2 and col.index[0] <= start + pd.Timedelta(days=5):
                r = float(col.iloc[-1] / col.iloc[0] - 1)
            else:
                r = betas.get(s, 1.0) * spy_ret
                proxied.append(s)
            port += w * r
        rows.append({"scenario": name, "start": a, "end": b, "spx_return": spy_ret, "portfolio_return": port,
                     "pnl": port * portfolio_value, "proxied": ", ".join(proxied)})
    return pd.DataFrame(rows)


def shock_test(weights: pd.Series, betas: dict[str, float], market_move: float) -> float:
    return float(sum(w * betas.get(s, 1.0) * market_move for s, w in weights.items()))
