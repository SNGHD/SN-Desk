"""Demo mode (python SNDesk.py --demo): everything on screen is invented, nothing touches the network."""
import socket
import sys
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from sndesk import demo
from sndesk import universe as real_universe
from sndesk.demo import universe as U
from sndesk.netio import SourceError
from sndesk.plugins import PANELS
from sndesk.services import Services
from sndesk.web.app import create_app

REAL_SP100 = set(real_universe.SP100)  # read at import, before any demo mode can change it


@pytest.fixture
def dsvc(tmp_path, monkeypatch):
    monkeypatch.setenv("SNDESK__KEYS__FINNHUB", "should-be-ignored")  # demo mode must not pick up user keys
    cfg = demo.demo_config(tmp_path)
    demo.fresh_database(cfg)
    s = Services(cfg, demo=True)
    yield s
    s.db.close()
    demo.teardown()


@pytest.fixture
def no_network(monkeypatch):
    """Fail loudly if anything tries to reach a non-local address."""
    real_connect = socket.socket.connect

    def guard(self, addr, *a, **k):
        host = addr[0] if isinstance(addr, tuple) else addr
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"demo mode tried to reach the network: {addr}")
        return real_connect(self, addr, *a, **k)
    monkeypatch.setattr(socket.socket, "connect", guard)


def test_demo_universe_is_invented():
    assert not (set(U.TICKERS) & REAL_SP100), "a demo ticker collides with an S&P 100 ticker"
    assert all(c.name for c in U.COMPANIES) and len(set(U.TICKERS)) == len(U.TICKERS)
    # nothing in the invented lists may look like the real ones
    assert not (set(U.INDICES) & set(real_universe.INDICES))
    assert not (set(U.SECTORS) & set(real_universe.SECTORS))


def test_demo_ignores_user_keys_and_has_own_database(dsvc, tmp_path):
    assert dsvc.demo and dsvc.http.offline
    assert not dsvc.finnhub.enabled and not dsvc.ai.enabled
    assert dsvc.cfg.data_dir == tmp_path / "data" / "demo"


def test_real_tickers_are_refused(dsvc):
    with pytest.raises(SourceError):
        dsvc.md.get_quote("AAPL")
    with pytest.raises(SourceError):
        dsvc.md.get_bars("NVDA", period="1y")
    assert dsvc.md.get_quote("NVRA").last == pytest.approx(U.BY_TICKER["NVRA"].price, rel=1e-6)


def test_every_panel_renders_offline_with_demo_data(dsvc, no_network):
    app = create_app(dsvc, start_scheduler=False)
    with TestClient(app, base_url="http://localhost:8051") as c:
        meta = c.get("/api/meta").json()
        assert meta["demo"] is True and meta["watchlist"]
        assert "Main" in meta["layouts"] and meta["layouts"]["Main"]["ticker"] == "NVRA"
        for pid in PANELS:
            r = c.get(f"/api/panel/{pid}", params={"ticker": "NVRA"})
            assert r.status_code == 200, pid
            body = r.json()
            assert body["meta"]["source"] == "demo data (invented)", pid
            texts = [b for b in body["blocks"] if (b or {}).get("cls") == "error"]
            assert not texts, (pid, texts)
            assert not any("Traceback" in (b or {}).get("text", "") for b in body["blocks"]), pid


def test_demo_only_panels_say_so(dsvc):
    app = create_app(dsvc, start_scheduler=False)
    with TestClient(app, base_url="http://localhost:8051") as c:
        for pid in demo.OFF:
            body = c.get(f"/api/panel/{pid}").json()
            assert "demo mode" in body["blocks"][0]["text"].lower(), pid


def test_insider_data_is_seeded_and_never_in_the_future(dsvc):
    n = dsvc.db.scalar("SELECT COUNT(*) FROM insider_tx")
    assert n > 60
    latest = dsvc.db.scalar("SELECT MAX(filed_at) FROM insider_tx")
    assert datetime.fromisoformat(latest) <= datetime.now(timezone.utc)
    assert dsvc.db.scalar("SELECT COUNT(DISTINCT owner_name) FROM insider_tx") > 20
    # one cluster purchase is planted so the cluster panel has something to show
    from sndesk.analytics import insiders as ins
    cl = ins.cluster_buys(dsvc.db, days=30)
    assert list(cl["ticker"]) == ["ZELV"]
    # the whole feed is invented: only demo tickers, no filing links
    tickers = {r["ticker"] for r in dsvc.db.query("SELECT DISTINCT ticker FROM insider_tx")}
    assert tickers <= set(U.TICKERS)
    assert not dsvc.db.scalar("SELECT COUNT(*) FROM insider_tx WHERE url IS NOT NULL AND url != ''")


def test_paper_account_adds_up(dsvc):
    b = dsvc.broker.get_balance()
    assert b.cash > 0 and b.starting_cash == 100_000
    assert b.equity == pytest.approx(b.cash + b.market_value)
    assert len(dsvc.broker.get_positions()) >= 3
    assert dsvc.journal.analytics()["overall"]["trades"] >= 2
    assert len(dsvc.broker.balance_history()) > 20


def test_teardown_restores_the_real_world(tmp_path):
    cfg = demo.demo_config(tmp_path)
    demo.fresh_database(cfg)
    before_yf = sys.modules.get("yfinance")
    s = Services(cfg, demo=True)
    assert "^DM500" in real_universe.INDICES and "yfinance" in sys.modules
    assert sys.modules["yfinance"].__name__.endswith("demo.fakeyf")
    s.db.close()
    demo.teardown()
    assert "^GSPC" in real_universe.INDICES and "^DM500" not in real_universe.INDICES
    assert set(real_universe.SP100) == REAL_SP100
    assert sys.modules.get("yfinance") is before_yf


def test_normal_mode_is_untouched(services):
    assert services.demo is False
    assert services.md.name == "synthetic"
