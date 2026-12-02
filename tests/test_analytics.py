import numpy as np
import pandas as pd
import pytest

from sndesk.analytics import insiders as ins
from sndesk.analytics import portfolio as pf
from sndesk.analytics import risk
from sndesk.journal import Journal
from sndesk.util import utcnow


def _tx(db, acc, owner, ticker, days_ago, code="P", value=100_000):
    d = (utcnow() - pd.Timedelta(days=days_ago)).date().isoformat()
    db.execute("INSERT INTO insider_tx(accession, seq, ticker, owner_cik, owner_name, role, tx_date, filed_at, code,"
               " shares, price, value, issuer_name) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (acc, 0, ticker, owner, f"Insider {owner}", "Director", d, d, code, value / 10, 10, value, "Test Co"))


def test_cluster_buys_and_net_activity(services):
    db = services.db
    for i, owner in enumerate(["1", "2", "3"]):
        _tx(db, f"a{i}", owner, "ABC", days_ago=5 + i)
    _tx(db, "b1", "9", "XYZ", days_ago=3)
    _tx(db, "s1", "4", "ABC", days_ago=2, code="S", value=50_000)
    cl = ins.cluster_buys(db, days=30)
    assert list(cl["ticker"]) == ["ABC"] and cl.iloc[0]["insiders"] == 3
    net = ins.net_activity(db, "ABC")
    assert net[0]["buy_value"] == 300_000 and net[0]["sell_value"] == 50_000 and net[0]["net_value"] == 250_000


def test_risk_metrics_on_known_series():
    idx = pd.bdate_range("2024-01-01", periods=300)
    r = pd.Series(np.r_[np.full(150, 0.001), np.full(150, -0.001)], index=idx)
    px = (1 + r).cumprod() * 100
    m = risk.summary(px)
    assert m["max_drawdown"] == pytest.approx(px.iloc[-1] / px.max() - 1)
    v = risk.var_cvar(pd.Series(np.random.default_rng(0).normal(0, 0.01, 5000)), 0.95)
    assert 0.014 < v["hist_var"] < 0.019


def test_optimizer_weights_sum_to_one(services):
    px = services.md.get_closes(["AAPL", "MSFT", "XOM", "JPM"], period="2y")
    for method in ("max_sharpe", "min_variance", "risk_parity"):
        res = pf.optimize(px, method, max_weight=0.5)
        assert res["weights"].sum() == pytest.approx(1.0) and (res["weights"] <= 0.5 + 1e-6).all()


def test_journal_round_trips_fifo(services):
    b = services.broker
    o1 = b.place_order("AAPL", "buy", 10, note="first", setup="breakout")
    b.place_order("AAPL", "buy", 10)
    b.place_order("AAPL", "sell", 15)
    trips = Journal(services.db).round_trips()
    assert list(trips["qty"]) == [10, 5]
    assert trips.iloc[0]["entry_order_id"] == o1.id and trips.iloc[0]["setup"] == "breakout"
    stats = Journal(services.db).analytics()["overall"]
    assert stats["trades"] == 2 and 0 <= stats["win_rate"] <= 1


def test_stress_test_runs_on_synthetic(services):
    w = pd.Series({"AAPL": 0.5, "MSFT": 0.5})
    df = pf.stress_test(services.md, w)
    assert not df.empty and {"scenario", "portfolio_return"} <= set(df.columns)
