"""SEC EDGAR client (official, free).

Covers: ticker -> CIK map, company submissions, Form 4 insider filings (per
ticker and the live "current filings" feed), 13D/13G activist filings, 13F-HR
institutional holdings, 8-K events and full filing text for the AI analyst.

The SEC requires a User-Agent with a contact e-mail and at most 10 requests per
second. Set ``[sec] user_agent`` in config.toml.
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import timedelta
from typing import Any

import pandas as pd

from ..config import Config
from ..db import Database
from ..netio import FOREVER, Http, SourceError
from ..util import utcnow

log = logging.getLogger(__name__)

SEC = "https://www.sec.gov"
DATA = "https://data.sec.gov"
FORM4 = {"4", "4/A"}
ACTIVIST = {"SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A",
            "SCHEDULE 13D", "SCHEDULE 13D/A", "SCHEDULE 13G", "SCHEDULE 13G/A"}
ITEMS_8K = {
    "1.01": "Material agreement", "1.02": "Agreement terminated", "1.03": "Bankruptcy",
    "1.05": "Cybersecurity incident", "2.01": "Acquisition/disposition completed", "2.02": "Results of operations",
    "2.03": "New debt obligation", "2.04": "Debt acceleration", "2.05": "Exit/restructuring costs",
    "2.06": "Impairment", "3.01": "Delisting notice", "3.02": "Unregistered equity sale",
    "3.03": "Shareholder rights modified", "4.01": "Auditor change", "4.02": "Non-reliance on financials",
    "5.01": "Change in control", "5.02": "Officer/director change", "5.03": "Bylaws amended",
    "5.07": "Shareholder vote", "5.08": "Director nominations", "7.01": "Reg FD disclosure",
    "8.01": "Other events", "9.01": "Financial statements/exhibits",
}

# Well-known 13F filers ("whales"). CIKs from EDGAR.
WHALES = {
    "BERKSHIRE": ("Berkshire Hathaway", "0001067983"),
    "BRIDGEWATER": ("Bridgewater Associates", "0001350694"),
    "RENAISSANCE": ("Renaissance Technologies", "0001037389"),
    "PERSHING": ("Pershing Square (Ackman)", "0001336528"),
    "SCION": ("Scion Asset Mgmt (Burry)", "0001649339"),
    "CITADEL": ("Citadel Advisors", "0001423053"),
    "TIGER": ("Tiger Global", "0001167483"),
    "APPALOOSA": ("Appaloosa (Tepper)", "0001656456"),
    "THIRDPOINT": ("Third Point (Loeb)", "0001040273"),
    "DUQUESNE": ("Duquesne Family Office (Druckenmiller)", "0001536411"),
    "BAUPOST": ("Baupost Group (Klarman)", "0001061768"),
    "GREENLIGHT": ("Greenlight Capital (Einhorn)", "0001079114"),
    "ARK": ("ARK Investment Mgmt", "0001697748"),
    "ICAHN": ("Icahn Capital", "0000921669"),
}

OFFERING_WORDS = re.compile(r"\b(public offering|underwritten|private placement|ipo|initial public offering|"
                            r"concurrent offering|registered direct)\b", re.I)


def _localname(tag: str) -> str:
    return tag.split("}", 1)[-1]


def _txt(el: ET.Element | None, path: str) -> str | None:
    if el is None:
        return None
    node = el.find(path)
    if node is None or node.text is None:
        return None
    t = node.text.strip()
    return t or None


def _flag(v: str | None) -> int:
    return 1 if (v or "").strip().lower() in ("1", "true", "yes") else 0


def _num(v: str | None) -> float | None:
    if v is None:
        return None
    try:
        return float(v.replace(",", ""))
    except ValueError:
        return None


def role_of(title: str | None, is_dir: int, is_off: int, is_ten: int) -> str:
    t = (title or "").lower()
    if "chief executive" in t or re.search(r"\bceo\b", t):
        return "CEO"
    if "chief financial" in t or re.search(r"\bcfo\b", t):
        return "CFO"
    if "chief operating" in t or re.search(r"\bcoo\b", t):
        return "COO"
    if re.search(r"\bpresident\b", t):
        return "President"
    if "chair" in t:
        return "Chair"
    if is_off:
        return "Officer"
    if is_dir:
        return "Director"
    if is_ten:
        return "10% Owner"
    return "Other"


def parse_form4(xml: bytes | str, accession: str, filed_at: str | None = None, url: str | None = None) -> list[dict]:
    """Parse a Form 4 XML document into one dict per non-derivative transaction."""
    root = ET.fromstring(xml if isinstance(xml, bytes) else xml.encode())
    for el in root.iter():  # strip namespaces if any
        el.tag = _localname(el.tag)
    form = _txt(root, "documentType") or "4"
    issuer = root.find("issuer")
    issuer_cik = (_txt(issuer, "issuerCik") or "").lstrip("0")
    issuer_name = _txt(issuer, "issuerName")
    ticker = (_txt(issuer, "issuerTradingSymbol") or "").upper().strip() or None
    owners = root.findall("reportingOwner")
    names, ciks = [], []
    is_dir = is_off = is_ten = is_other = 0
    titles = []
    for o in owners:
        names.append(_txt(o, "reportingOwnerId/rptOwnerName") or "?")
        ciks.append((_txt(o, "reportingOwnerId/rptOwnerCik") or "").lstrip("0"))
        rel = o.find("reportingOwnerRelationship")
        is_dir |= _flag(_txt(rel, "isDirector"))
        is_off |= _flag(_txt(rel, "isOfficer"))
        is_ten |= _flag(_txt(rel, "isTenPercentOwner"))
        is_other |= _flag(_txt(rel, "isOther"))
        if _txt(rel, "officerTitle"):
            titles.append(_txt(rel, "officerTitle"))
    title = "; ".join(dict.fromkeys(titles)) or None
    aff = _flag(_txt(root, "aff10b5One"))
    footnotes = {fn.get("id"): " ".join((fn.text or "").split()) for fn in root.findall("footnotes/footnote")}
    out = []
    for i, tx in enumerate(root.findall("nonDerivativeTable/nonDerivativeTransaction")):
        code = _txt(tx, "transactionCoding/transactionCode")
        shares = _num(_txt(tx, "transactionAmounts/transactionShares/value")) or 0.0
        price = _num(_txt(tx, "transactionAmounts/transactionPricePerShare/value"))
        fn_ids = [f.get("id") for f in tx.iter("footnoteId")]
        fn_text = " | ".join(footnotes.get(x, "") for x in fn_ids if footnotes.get(x))
        out.append({
            "accession": accession, "seq": i, "form": form, "ticker": ticker,
            "issuer_cik": issuer_cik, "issuer_name": issuer_name,
            "owner_cik": ciks[0] if ciks else None, "owner_name": " / ".join(names),
            "is_director": is_dir, "is_officer": is_off, "is_ten_pct": is_ten, "is_other": is_other,
            "officer_title": title, "role": role_of(title, is_dir, is_off, is_ten),
            "security": _txt(tx, "securityTitle/value"),
            "tx_date": (_txt(tx, "transactionDate/value") or "")[:10] or None,
            "filed_at": filed_at, "code": code,
            "acq_disp": _txt(tx, "transactionAmounts/transactionAcquiredDisposedCode/value"),
            "shares": shares, "price": price, "value": shares * price if price else None,
            "owned_after": _num(_txt(tx, "postTransactionAmounts/sharesOwnedFollowingTransaction/value")),
            "direct": _txt(tx, "ownershipNature/directOrIndirectOwnership/value"),
            "is_10b5_1": 1 if aff or "10b5-1" in fn_text.lower() else 0,
            "footnotes": fn_text or None, "noise_reason": None, "url": url,
        })
    classify_noise(out)
    return out


def classify_noise(txs: list[dict], min_purchase: float = 25_000) -> None:
    """Flag transactions that carry little signal (in place)."""
    exercise_days = {(t["owner_cik"], t["tx_date"]) for t in txs if t["code"] == "M"}
    for t in txs:
        code = t["code"]
        reason = None
        if code not in ("P", "S"):
            reason = {"A": "grant/award", "M": "option exercise", "F": "tax withholding", "G": "gift",
                      "C": "conversion", "J": "other", "D": "disposition to issuer", "X": "option exercise",
                      "W": "will/inheritance", "I": "discretionary"}.get(code or "", f"code {code}")
        elif not t["price"]:
            reason = "no price"
        elif code == "P" and (t["value"] or 0) < min_purchase:
            reason = "tiny purchase"
        elif code == "P" and OFFERING_WORDS.search(t["footnotes"] or ""):
            reason = "offering participation"
        elif code == "S" and t["is_10b5_1"]:
            reason = "10b5-1 plan sale"
        elif code == "S" and (t["owner_cik"], t["tx_date"]) in exercise_days:
            reason = "exercise-and-sell"
        t["noise_reason"] = reason


def parse_13f(xml: bytes | str) -> pd.DataFrame:
    root = ET.fromstring(xml if isinstance(xml, bytes) else xml.encode())
    rows = []
    for el in root.iter():
        if _localname(el.tag) != "infoTable":
            continue
        rec: dict[str, Any] = {}
        for child in el.iter():
            name = _localname(child.tag)
            if child.text and child.text.strip():
                rec[name] = child.text.strip()
        rows.append({"issuer": rec.get("nameOfIssuer"), "title_class": rec.get("titleOfClass"),
                     "cusip": (rec.get("cusip") or "").upper(), "value": _num(rec.get("value")) or 0.0,
                     "shares": _num(rec.get("sshPrnamt")) or 0.0, "sh_type": rec.get("sshPrnamtType"),
                     "put_call": (rec.get("putCall") or "").upper()})
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    return (df.groupby(["cusip", "put_call"], as_index=False)
              .agg(issuer=("issuer", "first"), title_class=("title_class", "first"),
                   value=("value", "sum"), shares=("shares", "sum")))


def parse_current_feed(atom: bytes | str) -> list[dict]:
    ns = {"a": "http://www.w3.org/2005/Atom"}
    root = ET.fromstring(atom if isinstance(atom, bytes) else atom.encode())
    out: dict[str, dict] = {}
    for e in root.findall("a:entry", ns):
        title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
        summary = e.findtext("a:summary", default="", namespaces=ns) or ""
        link_el = e.find("a:link", ns)
        link = link_el.get("href") if link_el is not None else ""
        m = re.search(r"AccNo:\s*([\d-]+)", summary) or re.search(r"/(\d{10}-\d{2}-\d{6})-index", link)
        if not m:
            continue
        acc = m.group(1)
        cik_m = re.search(r"/data/(\d+)/", link)
        role_m = re.search(r"\((Issuer|Reporting|Subject|Filed by)\)\s*$", title)
        name_m = re.match(r"^[^-]+-\s*(.*?)\s*\(\d+\)", title)
        rec = out.setdefault(acc, {"accession": acc, "form": title.split(" - ")[0].strip(),
                                   "updated": e.findtext("a:updated", default="", namespaces=ns), "link": link})
        role = role_m.group(1) if role_m else "Other"
        rec[f"{role.lower().replace(' ', '_')}_name"] = name_m.group(1) if name_m else title
        rec[f"{role.lower().replace(' ', '_')}_cik"] = cik_m.group(1) if cik_m else None
        rec.setdefault("cik", cik_m.group(1) if cik_m else None)
    return list(out.values())


class Edgar:
    def __init__(self, http: Http, cfg: Config, db: Database):
        self.http = http
        self.cfg = cfg
        self.db = db
        self._tickers: dict[str, dict] | None = None
        self._by_cik: dict[str, str] = {}

    # ------------------------------------------------------------ low level
    @property
    def headers(self) -> dict:
        return {"User-Agent": self.cfg.get("sec.user_agent"), "Accept-Encoding": "gzip, deflate"}

    def _get(self, url: str, ttl: float = 0, as_: str = "json", feed: str = "sec_edgar", params=None) -> Any:
        if not self.cfg.sec_user_agent_ok:
            raise SourceError("SEC EDGAR needs a contact e-mail. Set [sec] user_agent in config.toml, "
                              "e.g. user_agent = \"SN Desk yourname@example.com\"")
        return self.http.get(url, feed=feed, headers=self.headers, ttl=ttl, as_=as_, params=params,
                             rate=float(self.cfg.get("sec.requests_per_second", 8)))

    # ------------------------------------------------------------- tickers
    def ticker_map(self) -> dict[str, dict]:
        if self._tickers is None:
            js = self._get(f"{SEC}/files/company_tickers.json", ttl=86400)
            self._tickers = {}
            for rec in js.values():
                t = str(rec["ticker"]).upper()
                cik = str(rec["cik_str"])
                self._tickers[t] = {"cik": cik, "title": rec["title"], "ticker": t}
                self._by_cik.setdefault(cik, t)
        return self._tickers

    def cik(self, ticker: str) -> str:
        t = ticker.upper().replace(".", "-")
        rec = self.ticker_map().get(t)
        if not rec:
            raise LookupError(f"{ticker} is not in the SEC ticker list (US-listed companies only)")
        return rec["cik"]

    def ticker_for_cik(self, cik: str | int) -> str | None:
        self.ticker_map()
        return self._by_cik.get(str(int(cik)))

    def search(self, query: str, limit: int = 15) -> list[dict]:
        q = query.upper()
        out = [v for k, v in self.ticker_map().items() if k.startswith(q)]
        if len(out) < limit:
            out += [v for v in self.ticker_map().values() if q in v["title"].upper() and v not in out]
        return out[:limit]

    # --------------------------------------------------------- submissions
    def submissions(self, cik: str | int, ttl: float = 600) -> dict:
        return self._get(f"{DATA}/submissions/CIK{int(cik):010d}.json", ttl=ttl)

    def recent_filings(self, ticker: str | None = None, forms: set[str] | None = None, limit: int = 50,
                       cik: str | None = None) -> list[dict]:
        cik = cik or self.cik(ticker or "")
        sub = self.submissions(cik)
        r = sub.get("filings", {}).get("recent", {})
        out = []
        for i, form in enumerate(r.get("form", [])):
            if forms and form not in forms:
                continue
            acc = r["accessionNumber"][i]
            doc = r["primaryDocument"][i]
            base = f"{SEC}/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}"
            out.append({
                "accession": acc, "form": form, "filed": r["filingDate"][i],
                "accepted": (r.get("acceptanceDateTime") or [None] * (i + 1))[i],
                "report_date": (r.get("reportDate") or [None] * (i + 1))[i],
                "items": (r.get("items") or [""] * (i + 1))[i],
                "primary_doc": doc, "description": (r.get("primaryDocDescription") or [""] * (i + 1))[i],
                "url": f"{base}/{doc}", "folder": base, "index_url": f"{base}/{acc}-index.htm",
                "cik": str(int(cik)), "company": sub.get("name"),
            })
            if len(out) >= limit:
                break
        return out

    def filing_index(self, cik: str, accession: str) -> dict:
        return self._get(f"{SEC}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/index.json", ttl=FOREVER)

    # ------------------------------------------------------------- Form 4
    def _store_insider(self, txs: list[dict]) -> None:
        if not txs:
            return
        cols = list(txs[0].keys())
        self.db.executemany(
            f"INSERT OR REPLACE INTO insider_tx({','.join(cols)}) VALUES({','.join('?' * len(cols))})",
            [tuple(t[c] for c in cols) for t in txs])

    def _known(self, accession: str) -> bool:
        return bool(self.db.scalar("SELECT 1 FROM insider_tx WHERE accession=? LIMIT 1", (accession,)))

    def fetch_form4(self, cik: str, accession: str, primary_doc: str | None = None,
                    filed_at: str | None = None) -> list[dict]:
        folder = f"{SEC}/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
        if primary_doc:
            name = primary_doc.split("/")[-1]  # drop the "xslF345X05/" rendering prefix
        else:
            items = self.filing_index(cik, accession).get("directory", {}).get("item", [])
            xmls = [it["name"] for it in items if it["name"].lower().endswith(".xml")]
            if not xmls:
                return []
            name = xmls[0]
        xml = self._get(f"{folder}/{name}", ttl=FOREVER, as_="bytes")
        txs = parse_form4(xml, accession, filed_at=filed_at, url=f"{folder}/{accession}-index.htm")
        if txs and not txs[0]["ticker"]:
            t = self.ticker_for_cik(txs[0]["issuer_cik"]) if txs[0]["issuer_cik"] else None
            for tx in txs:
                tx["ticker"] = t
        return txs

    def form4_for_ticker(self, ticker: str, limit: int = 40) -> int:
        """Download (and cache) the latest Form 4 filings for one issuer. Returns # of new filings parsed."""
        new = 0
        for f in self.recent_filings(ticker, FORM4, limit=limit):
            if self._known(f["accession"]):
                continue
            try:
                txs = self.fetch_form4(f["cik"], f["accession"], f["primary_doc"], filed_at=f["accepted"] or f["filed"])
            except SourceError:
                raise
            except Exception as exc:
                log.warning("could not parse Form 4 %s: %s", f["accession"], exc)
                continue
            for t in txs:
                t["ticker"] = t["ticker"] or ticker.upper()
            self._store_insider(txs)
            new += 1
        return new

    def current_feed(self, form_type: str = "4", count: int = 100) -> list[dict]:
        atom = self._get(f"{SEC}/cgi-bin/browse-edgar", ttl=90, as_="bytes", feed="sec_form4_feed",
                         params={"action": "getcurrent", "type": form_type, "company": "", "dateb": "",
                                 "owner": "include", "start": 0, "count": count, "output": "atom"})
        return parse_current_feed(atom)

    def ingest_current_form4(self, count: int = 100) -> int:
        new = 0
        for e in self.current_feed("4", count):
            if self._known(e["accession"]):
                continue
            cik = e.get("issuer_cik") or e.get("cik")
            try:
                txs = self.fetch_form4(cik, e["accession"], filed_at=e.get("updated"))
            except SourceError:
                raise
            except Exception as exc:
                log.warning("Form 4 %s failed: %s", e["accession"], exc)
                continue
            self._store_insider(txs)
            new += 1
        return new

    # ------------------------------------------------------------ 13D / G
    def activist_filings(self, ticker: str, limit: int = 20) -> list[dict]:
        out = []
        for f in self.recent_filings(ticker, ACTIVIST, limit=limit):
            filer = None
            try:
                page = self._get(f["index_url"], ttl=FOREVER, as_="text")
                m = re.search(r'class="companyName">\s*([^<(]+?)\s*\(Filed by\)', page)
                filer = m.group(1).strip() if m else None
            except Exception:
                pass
            f["filer"] = filer
            f["kind"] = "Activist (13D)" if "13D" in f["form"] else "Passive (13G)"
            out.append(f)
        return out

    def current_activist(self, count: int = 40) -> list[dict]:
        rows = []
        for form in ("SC 13D", "SCHEDULE 13D", "SC 13G", "SCHEDULE 13G"):
            try:
                rows += self.current_feed(form, count)
            except SourceError:
                raise
            except Exception:
                continue
        dedup = {r["accession"]: r for r in rows}
        return sorted(dedup.values(), key=lambda r: r.get("updated") or "", reverse=True)

    # --------------------------------------------------------------- 13F
    def thirteen_f(self, cik: str, periods: int = 2) -> list[dict]:
        sub = self.submissions(cik, ttl=3600)
        r = sub.get("filings", {}).get("recent", {})
        seen, picks = set(), []
        for i, form in enumerate(r.get("form", [])):
            if form != "13F-HR":
                continue
            period = r["reportDate"][i]
            if period in seen:
                continue
            seen.add(period)
            picks.append((period, r["accessionNumber"][i], r["filingDate"][i], r["primaryDocument"][i]))
            if len(picks) >= periods:
                break
        out = []
        for period, acc, filed, primary in picks:
            cached = self.db.df("SELECT * FROM holdings_13f WHERE filer_cik=? AND period=?", (str(int(cik)), period))
            if cached.empty:
                items = self.filing_index(cik, acc).get("directory", {}).get("item", [])
                names = [it["name"] for it in items if it["name"].lower().endswith(".xml")]
                names.sort(key=lambda n: (n.lower() == primary.split("/")[-1].lower(), "info" not in n.lower()))
                df = pd.DataFrame()
                for n in names:
                    xml = self._get(f"{SEC}/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/{n}",
                                    ttl=FOREVER, as_="bytes")
                    df = parse_13f(xml)
                    if not df.empty:
                        break
                if df.empty:
                    continue
                if filed < "2023-01-03":  # value reported in $ thousands before 2023
                    df["value"] = df["value"] * 1000
                self.db.executemany(
                    "INSERT OR REPLACE INTO holdings_13f(filer_cik, period, cusip, put_call, issuer, title_class,"
                    " value, shares) VALUES(?,?,?,?,?,?,?,?)",
                    [(str(int(cik)), period, r_.cusip, r_.put_call, r_.issuer, r_.title_class, r_.value, r_.shares)
                     for r_ in df.itertuples()])
                cached = df
            out.append({"period": period, "accession": acc, "filed": filed, "holdings": cached,
                        "filer": sub.get("name")})
        return out

    # -------------------------------------------------------- 8-K / text
    def events_8k(self, ticker: str, limit: int = 25) -> list[dict]:
        out = []
        for f in self.recent_filings(ticker, {"8-K", "8-K/A"}, limit=limit):
            codes = [c.strip() for c in (f["items"] or "").split(",") if c.strip()]
            f["item_text"] = "; ".join(ITEMS_8K.get(c, c) for c in codes)
            out.append(f)
            self.db.execute(
                "INSERT OR REPLACE INTO filings(accession, cik, ticker, company, form, filed_at, report_date, items,"
                " url, title) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f["accession"], f["cik"], ticker.upper(), f["company"], f["form"], f["accepted"] or f["filed"],
                 f["report_date"], f["items"], f["url"], f["item_text"]))
        return out

    def filing_text(self, url: str) -> str:
        raw = self._get(url, ttl=FOREVER, as_="bytes")
        return html_to_text(raw)

    def latest_filing(self, ticker: str, form: str = "10-K", skip: int = 0) -> dict | None:
        forms = {form, form + "/A"} if not form.endswith("/A") else {form}
        filings = [f for f in self.recent_filings(ticker, forms, limit=10 + skip) if not f["form"].endswith("/A")]
        return filings[skip] if len(filings) > skip else None


def html_to_text(raw: bytes | str) -> str:
    try:
        import lxml.html
        doc = lxml.html.fromstring(raw if isinstance(raw, bytes) else raw.encode())
        for bad in doc.xpath("//script|//style|//ix:header", namespaces={"ix": "http://www.xbrl.org/2013/inlineXBRL"}):
            bad.drop_tree()
        text = doc.text_content()
    except Exception:
        s = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        text = re.sub(r"<[^>]+>", " ", s)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    return text.strip()


def recent_cutoff(days: int) -> str:
    return (utcnow() - timedelta(days=days)).date().isoformat()

