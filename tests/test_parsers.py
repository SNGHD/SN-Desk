from conftest import FIX

from sndesk.analytics.screener import translate
from sndesk.sources.macro import parse_treasury_csv
from sndesk.sources.news import parse_rss, tone
from sndesk.sources.sec import parse_13f, parse_current_feed, parse_form4
from sndesk.util import parse_number


def test_form4_parse_and_noise():
    txs = parse_form4((FIX / "form4.xml").read_bytes(), "0000320193-26-000101", filed_at="2026-11-02")
    assert len(txs) == 4
    buy, ex, sale, plan = txs
    assert buy["ticker"] == "AAPL" and buy["role"] == "CEO" and buy["is_director"] == 1
    assert buy["code"] == "P" and buy["value"] == 10000 * 250.50 and buy["noise_reason"] is None
    assert ex["noise_reason"] == "option exercise"
    assert sale["noise_reason"] == "exercise-and-sell"
    assert plan["is_10b5_1"] == 1 and plan["noise_reason"] == "10b5-1 plan sale"


def test_13f_parse_aggregates_by_cusip():
    df = parse_13f((FIX / "infotable.xml").read_bytes())
    aapl = df[(df.cusip == "037833100") & (df.put_call == "")].iloc[0]
    assert aapl.shares == 300_400_000 and aapl.value == 70_000_000_000
    assert (df.put_call == "PUT").sum() == 1


def test_current_feed_dedupes_and_tags_roles():
    rows = parse_current_feed((FIX / "current.atom").read_bytes())
    assert len(rows) == 1
    r = rows[0]
    assert r["accession"] == "0000320193-26-000101" and r["issuer_cik"] == "320193"
    assert r["reporting_name"] == "COOK TIMOTHY D"


def test_treasury_csv():
    df = parse_treasury_csv((FIX / "treasury.csv").read_text())
    assert 10.0 in df.columns and 0.125 in df.columns
    assert df[10.0].iloc[-1] == 3.95


def test_rss_and_tone():
    xml = b"""<rss><channel><item><title>Apple beats estimates, raises dividend</title><link>https://x/1</link>
    <pubDate>Mon, 02 Nov 2026 14:00:00 GMT</pubDate></item></channel></rss>"""
    items = parse_rss(xml, "AAPL")
    assert items[0]["headline"].startswith("Apple") and items[0]["ts"].startswith("2026-11-02")
    assert tone("Apple beats estimates") > 0 > tone("Shares plunge after downgrade")


def test_screener_translation():
    assert translate("3+ insider buys in 30 days, market cap over $1B") == \
        "insider_buys_30d >= 3 and market_cap > 1000000000.0"
    assert translate("pe under 15 and dividend yield over 3%") == "pe < 15 and div_yield > 0.03"


def test_parse_number():
    assert parse_number("$1.5B") == 1.5e9 and parse_number("250k") == 250_000 and parse_number("12%") == 0.12
