import json

import pytest
from fastapi.testclient import TestClient

from sndesk.plugins import PANELS
from sndesk.web.app import create_app
from sndesk.web.commands import parse, parse_order


@pytest.fixture
def client(services):
    app = create_app(services, start_scheduler=False)
    with TestClient(app) as c:
        yield c


def test_meta_and_index(client):
    assert "SN Desk" in client.get("/").text
    meta = client.get("/api/meta").json()
    assert len(meta["panels"]) >= 50 and "Main" in meta["layouts"]


def test_every_panel_renders(client):
    for pid in PANELS:
        r = client.get(f"/api/panel/{pid}", params={"ticker": "AAPL", "args": "[]", "params": "{}"})
        assert r.status_code == 200, pid
        body = r.json()
        assert body["blocks"] is not None
        assert not any("Traceback" in (b or {}).get("text", "") for b in body["blocks"]), pid


def test_order_via_command_line(client):
    r = client.get("/api/cmd", params={"q": "BUY 10 AAPL LMT 1000 GTC breakout", "ticker": "SPY"}).json()
    assert r["ok"] and "FILLED" in r["message"]
    r = client.get("/api/cmd", params={"q": "SELL 50 AAPL"}).json()
    assert not r["ok"] or "REJECTED" in r["message"]


def test_command_parsing(services):
    from sndesk.plugins import load_plugins
    load_plugins()
    assert parse(services, "AAPL")["action"] == "ticker"
    assert parse(services, "AAPL US Equity GP 5Y") == {"action": "open", "panel": "chart", "ticker": "AAPL", "args": ["5Y"]}
    assert parse(services, "SPY REPORT")["panel"] == "report"
    assert parse(services, "INSIDERS", "MSFT")["ticker"] == "MSFT"
    assert parse(services, "LAYOUT SAVE morning")["op"] == "save"
    o = parse_order("buy 100 AAPL STPLMT 170 169 GTC stop entry".split(), None)
    assert o == {"symbol": "AAPL", "side": "buy", "qty": 100, "order_type": "stop_limit", "limit_price": 169,
                 "stop_price": 170, "tif": "gtc", "note": "stop entry"}


def test_actions_and_layouts(client):
    r = client.post("/api/action/journal_add", json={"symbol": "AAPL", "why": "test"}).json()
    assert r["ok"]
    r = client.post("/api/action/alert_add", json={"kind": "price_above", "symbol": "AAPL", "value": "1"}).json()
    assert r["ok"]
    assert client.post("/api/layouts/test", json={"ticker": "AAPL", "panels": [{"id": "des"}]}).json()["ok"]
    assert "test" in client.get("/api/meta").json()["layouts"]
    r = client.post("/api/action/replay_start", json={"day": "2026-10-30", "symbols": "AAPL", "interval": "15m"}).json()
    assert r["ok"], r
    assert client.post("/api/action/replay_step", json={"n": 3}).json()["ok"]
    assert json.loads(client.get("/api/panel/replay").text)["title"].startswith("Replay")
