"""Tests for the local-only guards and the opt-in behaviour of restricted data sources."""
import pytest
from fastapi.testclient import TestClient

from sndesk.netio import SourceError
from sndesk.sources.congress import Congress
from sndesk.web.app import create_app


@pytest.fixture
def client(services):
    with TestClient(create_app(services, start_scheduler=False)) as c:
        yield c


def test_same_origin_is_allowed(client):
    assert client.get("/api/meta").status_code == 200
    assert client.get("/api/meta", headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"}).status_code == 200


def test_foreign_host_header_is_refused(client):
    assert client.get("/api/meta", headers={"Host": "evil.example"}).status_code == 403


def test_cross_origin_and_cross_site_are_refused(client):
    assert client.get("/api/cmd", params={"q": "BUY 1 AAPL"}, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.get("/api/meta", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert client.get("/api/meta", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.post("/api/action/journal_add", json={}, headers={"Origin": "null"}).status_code == 403


def test_security_headers(client):
    h = client.get("/").headers
    assert "default-src 'self'" in h["content-security-policy"]
    assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"


def test_ui_loads_nothing_from_other_sites(client):
    html = client.get("/").text
    assert "googleapis" not in html and "http://" not in html.replace("http://www.w3.org", "")


def test_senate_efd_needs_explicit_opt_in(services):
    c = Congress(services.http, services.cfg, services.db)
    with pytest.raises(SourceError, match="disabled"):
        c.refresh_senate()
