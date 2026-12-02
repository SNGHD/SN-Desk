# Data sources and their terms

SN Desk contains **no market data of its own**. When you run it, *your* computer fetches data from the services
below, using *your* IP address and *your* API keys. You (not the author) are the user of that data and are
responsible for following each provider's terms. This page is a practical summary, not legal advice. Terms change,
so read the current terms before relying on a source.

**General rules that apply to everything**

* Use the data for **personal, non-commercial research** unless the provider's terms say otherwise.
* **Do not publish or redistribute** the data, the local database (`data/sndesk.db`), the HTTP cache, or generated
  reports. They are git-ignored on purpose. Do not commit them.
* Respect rate limits. The built-in client rate-limits per host and caches responses.
* Names of insiders and members of Congress in filings are personal data. They are public records, but keep them
  local. If you are in the EU/EEA, do not build a public service or publish a dataset from them without legal advice.

**Demo mode** (`python SNDesk.py --demo`) uses none of these sources. Every company, price, person, fund and
number in it is invented, it never touches the network, and it ignores your keys. Screenshots and reports made in
demo mode therefore show no third-party data.

## How each source is accessed

| Source | Used for | Access | Notes |
|---|---|---|---|
| SEC EDGAR (`www.sec.gov`, `data.sec.gov`) | Form 4, 13F, 13D/G, 8-K, 10-K/10-Q | Official, free | SEC fair-access policy: max 10 requests/s (we stay at 8) and a descriptive `User-Agent` with a real contact e-mail. Set it in `config.toml`. |
| House Clerk disclosures (`disclosures-clerk.house.gov`) | Congress trades (House) | Official public files | Federal law limits how financial disclosure reports may be used (5 U.S.C. § 13107): not for unlawful purposes, commercial purposes (except news/media), credit decisions, or soliciting money. |
| **Senate eFD** (`efdsearch.senate.gov`) | Congress trades (Senate) | Website; **off by default** | The site requires each visitor to accept terms of use (same restrictions as above). SN Desk does **not** accept them for you. Read them and set `[sources] senate_efd_accept_terms = true` only if you agree and your use is personal and non-commercial. |
| Quiver Quantitative, Unusual Whales | Congress trades, options flow | Official API, **paid**, your key | Their terms forbid sharing the data. |
| Yahoo Finance via the `yfinance` package | Default prices, fundamentals, analyst data, options, news | **Unofficial** | Not an official Yahoo API and not affiliated with Yahoo. Yahoo's terms generally allow personal use only, and the package can break at any time. Switch `[market_data] provider` if you prefer an official feed. |
| Yahoo RSS, Google News RSS | News headlines | Public feeds | For your own reading. Do not republish headlines or articles. |
| Alpaca, Tiingo, Polygon, Twelve Data, Alpha Vantage, Finnhub, Financial Modeling Prep | Prices, news, fundamentals | Official APIs, your key | Free tiers are normally personal-use only and forbid redistribution. |
| Stooq | Daily prices (optional provider) | Public CSV | Personal use. |
| FRED (St. Louis Fed) | Macro series, release calendar | Official API / CSV | Follow the FRED terms. Some series (for example ICE BofA credit spreads) are copyrighted by third parties and carry extra limits. |
| US Treasury | Yield curve | Public domain | |
| FINRA | Daily short-sale volume | Public files | Personal use. Do not redistribute. |
| CoinGecko | Crypto prices | Public API | Rate-limited. Attribution is required if you display the data publicly. |
| Binance / Coinbase | Optional live crypto ticks | Public WebSocket market data | Off by default. Check availability and terms in your country. |
| Reddit | Sentiment | Official API, **your own credentials** | Create your own "script" app and follow the Reddit Data API terms. Personal, non-commercial use only. |
| StockTwits | Sentiment | Public endpoint, no key | May be blocked or restricted by StockTwits at any time. Personal use. |
| GDELT | News tone | Public API | Free. Credit GDELT if you publish results. |
| Google Trends via `pytrends` | Search interest | **Unofficial**, optional, not in `requirements.txt` | Install only if you accept that. |
| OpenFIGI | CUSIP to ticker mapping | Official API | Follow the OpenFIGI terms. |
| Norges Bank, SSB (Statistics Norway) | Norwegian rates, FX, statistics | Open data (NLOD) | Attribution required. |
| ECB, IMF, World Bank, OECD | International macro data | Open data | Attribution and each body's terms apply. |
| Oslo Børs NewsWeb (`api3.oslo.oslobors.no`) | Norwegian company announcements | **Undocumented** endpoint used by the NewsWeb site | No public API contract. It may change or be restricted. Personal use. |
| Anthropic API (optional) | AI analyst | Official API, your key | Text from SEC filings and your questions is sent to Anthropic when you use the AI panel. Follow Anthropic's usage policies and terms. |
| Telegram, Discord, SMTP (optional) | Alerts | Your own accounts | Messages are sent from your account or bot. |

OpenInsider scraping was **removed** from this project: SEC EDGAR already covers insider data and a scraped
third-party site is not a safe thing to ship.

## If you want to share results

Screenshots and your own written analysis are generally fine. Raw data exports, the database, and full reports
built from licensed or restricted feeds are not. When in doubt, link to the source instead of copying it.
