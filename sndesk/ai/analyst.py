"""AI analyst panel (Claude via the Anthropic API).

* Summarise the latest 10-K / 10-Q straight from SEC EDGAR
* Flag changes in Risk Factors (Item 1A) between the last two 10-Ks
* Summarise an earnings call transcript you paste in
* Answer questions in plain English with the terminal's data as context
* Extract suppliers/customers from the 10-K for the supply-chain map

Set ``[keys] anthropic`` in config.toml. The model is ``[ai] model``.
Outputs are cached in the database so repeated questions cost nothing.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import logging
import re
from typing import TYPE_CHECKING

from ..netio import SourceError
from ..util import iso

if TYPE_CHECKING:
    from ..services import Services

log = logging.getLogger(__name__)

SYSTEM = ("You are a careful equity research analyst inside a personal research terminal. Be concise and concrete, "
          "use numbers from the provided material, separate facts from interpretation, and say clearly when the "
          "material does not contain the answer. Never give personalised investment advice; this is research, "
          "and the user trades paper money only.")


def extract_section(text: str, start_pat: str, end_pats: list[str]) -> str:
    """Return the longest span between a heading and the next heading (skips the table of contents)."""
    best = ""
    for m in re.finditer(start_pat, text, flags=re.I):
        rest = text[m.end():]
        ends = [e.start() for p in end_pats for e in [re.search(p, rest, flags=re.I)] if e]
        span = rest[: min(ends)] if ends else rest[:200_000]
        if len(span) > len(best):
            best = span
    return best.strip()


def risk_factors(text: str) -> str:
    return extract_section(text, r"item\s*1a\.?\s*[\-–—:.]?\s*risk\s+factors",
                           [r"item\s*1b\.?\s*[\-–—:.]?\s*unresolved", r"item\s*1c\.?\s*[\-–—:.]?\s*cybersecurity",
                            r"item\s*2\.?\s*[\-–—:.]?\s*properties"])


def paragraphs(section: str, min_len: int = 120) -> list[str]:
    parts = re.split(r"\n\s*\n|(?<=\.)\s{2,}", section)
    out = [" ".join(p.split()) for p in parts]
    return [p for p in out if len(p) >= min_len]


def diff_paragraphs(old: list[str], new: list[str], cutoff: float = 0.8) -> dict:
    added = [p for p in new if not difflib.get_close_matches(p, old, n=1, cutoff=cutoff)]
    removed = [p for p in old if not difflib.get_close_matches(p, new, n=1, cutoff=cutoff)]
    return {"added": added, "removed": removed, "old_count": len(old), "new_count": len(new)}


class AIAnalyst:
    def __init__(self, services: "Services"):
        self.s = services

    @property
    def enabled(self) -> bool:
        return bool(self.s.cfg.key("anthropic"))

    @property
    def model(self) -> str:
        return self.s.cfg.get("ai.model", "claude-sonnet-5-5")

    def _ask(self, prompt: str, cache_key: str | None = None, max_tokens: int | None = None) -> str:
        if not self.enabled:
            raise SourceError("anthropic: add your API key to [keys] anthropic in config.toml to use the AI analyst")
        key = hashlib.sha256(f"{self.model}|{cache_key or prompt}".encode()).hexdigest()
        cached = self.s.db.one("SELECT output FROM ai_cache WHERE key=?", (key,))
        if cached:
            return cached["output"]
        import anthropic
        client = anthropic.Anthropic(api_key=self.s.cfg.key("anthropic"))
        try:
            resp = client.messages.create(model=self.model, max_tokens=max_tokens or int(self.s.cfg.get("ai.max_tokens", 2000)),
                                          system=SYSTEM, messages=[{"role": "user", "content": prompt}])
        except Exception as exc:
            self.s.feeds.fail("anthropic", str(exc))
            raise SourceError(f"anthropic: {exc}") from exc
        self.s.feeds.ok("anthropic")
        text = "".join(getattr(b, "text", "") for b in resp.content)
        self.s.db.execute("INSERT OR REPLACE INTO ai_cache(key, created_at, model, output) VALUES(?,?,?,?)",
                          (key, iso(), self.model, text))
        return text

    def _clip(self, text: str) -> str:
        limit = int(self.s.cfg.get("ai.max_filing_chars", 250_000))
        return text if len(text) <= limit else text[: limit // 2] + "\n...[truncated]...\n" + text[-limit // 2:]

    # ---------------------------------------------------------------- tasks
    def summarize_filing(self, ticker: str, form: str = "10-K") -> dict:
        meta = self.s.edgar.latest_filing(ticker, form)
        if not meta:
            raise LookupError(f"no {form} found for {ticker}")
        text = self.s.edgar.filing_text(meta["url"])
        prompt = (f"Summarise this {form} for {ticker.upper()} (filed {meta['filed']}, period {meta['report_date']}).\n"
                  "Sections: 1) Business in 3 bullets 2) Results & key numbers vs prior period 3) Guidance/outlook "
                  "4) Capital allocation 5) Biggest risks 6) Red flags or unusual items 7) Questions an analyst "
                  "should ask management.\n\n<filing>\n" + self._clip(text) + "\n</filing>")
        return {"meta": meta, "summary": self._ask(prompt, cache_key=f"summary|{meta['accession']}")}

    def risk_factor_changes(self, ticker: str) -> dict:
        new_meta = self.s.edgar.latest_filing(ticker, "10-K", 0)
        old_meta = self.s.edgar.latest_filing(ticker, "10-K", 1)
        if not new_meta or not old_meta:
            raise LookupError(f"need two 10-K filings for {ticker}")
        new_rf = risk_factors(self.s.edgar.filing_text(new_meta["url"]))
        old_rf = risk_factors(self.s.edgar.filing_text(old_meta["url"]))
        d = diff_paragraphs(paragraphs(old_rf), paragraphs(new_rf))
        out = {"new": new_meta, "old": old_meta, **d, "analysis": None}
        if self.enabled and (d["added"] or d["removed"]):
            added = "\n\n".join(d["added"])[:60_000]
            removed = "\n\n".join(d["removed"])[:30_000]
            prompt = (f"Risk factor changes in {ticker.upper()}'s 10-K ({old_meta['report_date']} -> "
                      f"{new_meta['report_date']}). Classify each material change as NEW risk, ESCALATED, "
                      "SOFTENED or REMOVED, rank by importance, and explain in one line why it matters. Ignore "
                      "pure wording edits.\n\n<added_or_rewritten>\n" + added + "\n</added_or_rewritten>\n\n"
                      "<removed_or_rewritten>\n" + removed + "\n</removed_or_rewritten>")
            out["analysis"] = self._ask(prompt, cache_key=f"riskdiff|{new_meta['accession']}|{old_meta['accession']}")
        return out

    def summarize_transcript(self, ticker: str, transcript: str) -> str:
        prompt = (f"Earnings call transcript for {ticker.upper()}. Give: headline numbers, guidance changes, tone "
                  "of management (confident/defensive), the 5 most important analyst Q&A exchanges, and anything "
                  "that contradicts prior messaging.\n\n<transcript>\n" + self._clip(transcript) + "\n</transcript>")
        return self._ask(prompt, max_tokens=2500)

    def ask(self, ticker: str | None, question: str, context: dict | None = None) -> str:
        ctx = json.dumps(context or {}, default=str)[:60_000]
        prompt = (f"Question about {ticker.upper() if ticker else 'the market'}: {question}\n\n"
                  f"Terminal data (JSON, may be partial):\n{ctx}\n\nIf the data is insufficient, say what is "
                  "missing and answer from general knowledge, clearly labelled as such.")
        return self._ask(prompt)

    def extract_supply_chain(self, ticker: str) -> list[dict]:
        meta = self.s.edgar.latest_filing(ticker, "10-K")
        if not meta:
            return []
        text = self.s.edgar.filing_text(meta["url"])
        prompt = ("From this 10-K, list named suppliers, customers, partners and competitors. Return ONLY a JSON "
                  'array of objects {"name": str, "ticker": str|null, "relation": "supplier"|"customer"|'
                  '"partner"|"competitor", "note": str}. Use null for unknown tickers.\n\n<filing>\n'
                  + self._clip(text) + "\n</filing>")
        raw = self._ask(prompt, cache_key=f"supply|{meta['accession']}", max_tokens=3000)
        m = re.search(r"\[[\s\S]*\]", raw)
        try:
            return json.loads(m.group(0)) if m else []
        except json.JSONDecodeError:
            return []
