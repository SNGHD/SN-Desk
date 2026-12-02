"""Congress trading tracker.

* House: official Clerk disclosure index (yearly ZIP of XML) + PTR PDFs, parsed best-effort.
* Senate: official eFD search (efdsearch.senate.gov), periodic transaction reports.
* Quiver Quantitative API (optional key) gives a clean, already-parsed feed.
"""
from __future__ import annotations

import hashlib
import io
import logging
import re
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime

import requests

from ..config import Config
from ..db import Database
from ..netio import FOREVER, Http, SourceError

log = logging.getLogger(__name__)

HOUSE_INDEX = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
HOUSE_PTR = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc}.pdf"
SENATE = "https://efdsearch.senate.gov"
AMOUNT = re.compile(r"\$[\d,]+\s*-\s*\$[\d,]+|Over \$[\d,]+|\$[\d,]+\s*\+")
TYPE_WORDS = {"P": "Purchase", "S": "Sale", "S (partial)": "Sale (partial)", "E": "Exchange"}


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


class Congress:
    def __init__(self, http: Http, cfg: Config, db: Database):
        self.http = http
        self.cfg = cfg
        self.db = db

    def _store(self, rows: list[dict]) -> int:
        if not rows:
            return 0
        cols = ["id", "chamber", "member", "filed_at", "tx_date", "ticker", "asset", "tx_type", "amount", "owner",
                "url", "source"]
        self.db.executemany(f"INSERT OR REPLACE INTO congress_trades({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
                            [tuple(r.get(c) for c in cols) for r in rows])
        return len(rows)

    # ------------------------------------------------------------- Quiver
    def refresh_quiver(self) -> int:
        key = self.cfg.key("quiver")
        if not key:
            return 0
        js = self.http.get("https://api.quiverquant.com/beta/live/congresstrading", feed="congress:quiver",
                           headers={"Authorization": f"Bearer {key}", "Accept": "application/json"}, ttl=3600)
        rows = []
        for r in js or []:
            member = r.get("Representative") or r.get("Name") or ""
            rows.append({"id": _id("q", member, r.get("TransactionDate"), r.get("Ticker"), r.get("Transaction"),
                                   r.get("Range") or r.get("Amount")),
                         "chamber": r.get("House") or r.get("Chamber") or "", "member": member,
                         "filed_at": r.get("ReportDate"), "tx_date": r.get("TransactionDate"),
                         "ticker": (r.get("Ticker") or "").upper() or None, "asset": r.get("Description") or r.get("Ticker"),
                         "tx_type": r.get("Transaction"), "amount": r.get("Range") or str(r.get("Amount") or ""),
                         "owner": None, "url": None, "source": "Quiver"})
        return self._store(rows)

    # -------------------------------------------------------------- House
    def house_filings(self, year: int | None = None) -> list[dict]:
        year = year or date.today().year
        blob = self.http.get(HOUSE_INDEX.format(year=year), feed="congress:house", as_="bytes", ttl=6 * 3600)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            name = next(n for n in z.namelist() if n.lower().endswith(".xml"))
            root = ET.fromstring(z.read(name))
        out = []
        for m in root.iter("Member"):
            if (m.findtext("FilingType") or "") != "P":  # periodic transaction report
                continue
            doc = m.findtext("DocID")
            member = " ".join(x for x in [m.findtext("Prefix"), m.findtext("First"), m.findtext("Last"),
                                          m.findtext("Suffix")] if x)
            filed = m.findtext("FilingDate") or ""
            try:
                filed_iso = datetime.strptime(filed, "%m/%d/%Y").date().isoformat()
            except ValueError:
                filed_iso = filed
            out.append({"doc": doc, "member": member, "district": m.findtext("StateDst"), "filed": filed_iso,
                        "url": HOUSE_PTR.format(year=year, doc=doc)})
        return sorted(out, key=lambda r: r["filed"], reverse=True)

    def parse_house_ptr(self, url: str) -> list[dict]:
        """Extract (ticker, type, date, amount) rows from a House PTR PDF. Best effort: scanned PDFs yield nothing."""
        from pypdf import PdfReader

        blob = self.http.get(url, feed="congress:house", as_="bytes", ttl=FOREVER)
        text = "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(blob)).pages)
        text = text.replace("\x00", "")
        rows = []
        for m in re.finditer(r"([^\n]{0,120}?)\(([A-Z][A-Z.\-]{0,6})\)\s*\[(\w{2})\]\s*([\s\S]{0,160}?)"
                             r"(P|S \(partial\)|S|E)\s+(\d{2}/\d{2}/\d{4})\s+(\d{2}/\d{2}/\d{4})\s*"
                             r"(\$[\d,]+\s*-?\s*\n?\s*\$?[\d,]*|Over \$[\d,]+)?", text):
            asset, ticker, kind, _, typ, txd, _notif, amount = m.groups()
            try:
                tx_iso = datetime.strptime(txd, "%m/%d/%Y").date().isoformat()
            except ValueError:
                tx_iso = txd
            rows.append({"ticker": ticker, "asset": " ".join((asset or "").split())[-80:] or ticker,
                         "asset_type": kind, "tx_type": TYPE_WORDS.get(typ, typ), "tx_date": tx_iso,
                         "amount": " ".join((amount or "").split())})
        return rows

    def refresh_house(self, max_filings: int = 40) -> int:
        n = 0
        for f in self.house_filings()[:max_filings]:
            fid = _id("house-doc", f["doc"])
            if self.db.scalar("SELECT 1 FROM settings WHERE key=?", (f"congress_doc_{fid}",)):
                continue
            try:
                trades = self.parse_house_ptr(f["url"])
            except SourceError:
                raise
            except Exception as exc:
                log.info("House PTR %s not parsed: %s", f["doc"], exc)
                trades = []
            rows = [{"id": _id("h", f["doc"], i), "chamber": "House", "member": f["member"], "filed_at": f["filed"],
                     "tx_date": t["tx_date"], "ticker": t["ticker"], "asset": t["asset"], "tx_type": t["tx_type"],
                     "amount": t["amount"], "owner": None, "url": f["url"], "source": "House Clerk"}
                    for i, t in enumerate(trades)]
            if not trades:  # keep the filing visible even if the PDF could not be parsed
                rows = [{"id": _id("h", f["doc"], "filing"), "chamber": "House", "member": f["member"],
                         "filed_at": f["filed"], "tx_date": None, "ticker": None, "asset": "(see PDF)",
                         "tx_type": "PTR filed", "amount": None, "owner": None, "url": f["url"],
                         "source": "House Clerk"}]
            n += self._store(rows)
            self.db.kv_set(f"congress_doc_{fid}", True)
        return n

    # ------------------------------------------------------------- Senate
    def _senate_session(self) -> tuple[requests.Session, str]:
        # The eFD site makes visitors accept terms of use before searching. We only ever do that after the
        # user has read them and switched [sources] senate_efd_accept_terms on themselves.
        if not self.cfg.get("sources.senate_efd_accept_terms"):
            raise SourceError(
                "congress:senate: disabled. efdsearch.senate.gov requires you to accept its terms of use "
                "(no commercial use, no fundraising). Read them, and if you agree and your use is personal, set "
                "[sources] senate_efd_accept_terms = true in config.toml. See DATA_SOURCES.md.")
        s = requests.Session()
        s.headers["User-Agent"] = "SNDesk/1.0 (personal research tool)"
        home = s.get(f"{SENATE}/search/home/", timeout=20)
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', home.text)
        if not token:
            raise SourceError("congress:senate: could not read eFD agreement form")
        s.post(f"{SENATE}/search/home/", data={"prohibition_agreement": "1", "csrfmiddlewaretoken": token.group(1)},
               headers={"Referer": f"{SENATE}/search/home/"}, timeout=20)
        return s, s.cookies.get("csrftoken", token.group(1))

    def refresh_senate(self, max_reports: int = 25) -> int:
        try:
            s, csrf = self._senate_session()
            start = date(date.today().year - 1, 1, 1).strftime("%m/%d/%Y 00:00:00")
            resp = s.post(f"{SENATE}/search/report/data/", timeout=30, headers={
                "Referer": f"{SENATE}/search/", "X-CSRFToken": csrf}, data={
                "start": "0", "length": str(max_reports), "report_types": "[11]", "filer_types": "[]",
                "submitted_start_date": start, "submitted_end_date": "", "candidate_state": "",
                "senator_state": "", "office_id": "", "first_name": "", "last_name": "",
                "csrfmiddlewaretoken": csrf, "order[0][column]": "4", "order[0][dir]": "desc"})
            resp.raise_for_status()
            reports = resp.json().get("data", [])
        except SourceError:
            raise
        except Exception as exc:
            self.http.feeds.fail("congress:senate", str(exc))
            raise SourceError(f"congress:senate: {exc}") from exc
        n = 0
        import lxml.html
        for first, last, _full, link_html, filed in reports:
            m = re.search(r'href="([^"]+)"', link_html)
            if not m or "/ptr/" not in m.group(1):
                continue
            url = SENATE + m.group(1)
            if self.db.scalar("SELECT 1 FROM congress_trades WHERE url=? LIMIT 1", (url,)):
                continue
            try:
                page = s.get(url, timeout=30).text
                doc = lxml.html.fromstring(page)
            except Exception:
                continue
            rows = []
            for i, tr in enumerate(doc.xpath("//table//tbody/tr")):
                cells = [" ".join(td.text_content().split()) for td in tr.xpath("./td")]
                if len(cells) < 8:
                    continue
                _, txd, owner, ticker, asset, _atype, typ, amount = cells[:8]
                try:
                    tx_iso = datetime.strptime(txd, "%m/%d/%Y").date().isoformat()
                except ValueError:
                    tx_iso = txd
                rows.append({"id": _id("s", url, i), "chamber": "Senate", "member": f"{first} {last}".strip(),
                             "filed_at": _mdy(filed), "tx_date": tx_iso,
                             "ticker": None if ticker in ("--", "") else ticker.upper(), "asset": asset,
                             "tx_type": typ, "amount": amount, "owner": owner, "url": url, "source": "Senate eFD"})
            n += self._store(rows)
        self.http.feeds.ok("congress:senate")
        return n

    def refresh(self) -> dict:
        out = {}
        for name, fn in (("quiver", self.refresh_quiver), ("house", self.refresh_house),
                         ("senate", self.refresh_senate)):
            try:
                out[name] = fn()
            except Exception as exc:
                out[name] = f"error: {exc}"
        return out

    def trades(self, ticker: str | None = None, member: str | None = None, limit: int = 300) -> list[dict]:
        sql = "SELECT * FROM congress_trades WHERE 1=1"
        params: list = []
        if ticker:
            sql += " AND ticker=?"
            params.append(ticker.upper())
        if member:
            sql += " AND member LIKE ?"
            params.append(f"%{member}%")
        return self.db.query(sql + " ORDER BY COALESCE(filed_at, tx_date) DESC LIMIT ?", params + [limit])


def _mdy(s: str) -> str:
    try:
        return datetime.strptime(s.strip(), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return s
