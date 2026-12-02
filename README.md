# SN Desk — trading research terminal

A terminal-style research and **paper-trading** terminal in Python. It runs on your own PC
and opens in your browser. It uses fake money only: there is no live trading and no real broker.

> **Hobby project, not financial advice.** Research and paper trading only. Data comes from third-party sources
> you connect yourself, for personal use. Read [DISCLAIMER.md](DISCLAIMER.md) and [DATA_SOURCES.md](DATA_SOURCES.md)
> before you use it. Licensed under the [MIT License](LICENSE).

```
SNDesk.py               start here (VS Code: F5)
config.example.toml     copied to config.toml on first run; your keys go there
sndesk/                 the application
plugins/                your own panels (example_plugin.py)
notebooks/              Jupyter research notebook
tests/                  pytest suite (35 tests, runs offline)
data/                   created at runtime: database, logs, reports (git-ignored, keep private)
DISCLAIMER.md  DATA_SOURCES.md  SECURITY.md  THIRD_PARTY_LICENSES.md  LICENSE
```

## 1. Quick start (Windows + VS Code)

1. Install **Python 3.10 or newer** (3.12 recommended) from python.org. During setup, tick *Add python.exe to PATH*.
2. Install the VS Code extensions *Python* and *Jupyter* (Microsoft).
3. Double-click `setup.bat`. It creates `.venv`, installs the requirements and copies the VS Code settings from
   `vscode-config/` into `.vscode/` (launch configs for F5, tasks, test settings). Reopen the folder in VS Code
   afterwards and select the `.venv` interpreter if asked.
4. Open `config.toml` and set your contact e-mail. The SEC requires it for insider, 13F and filing data:
   ```toml
   [sec]
   user_agent = "SN Desk yourname@example.com"
   ```
5. Press **F5** and pick **SN Desk terminal**, or double-click `run.bat`. The browser opens at http://localhost:8050.

To look around without internet, or to take screenshots without showing anyone else's data, run the **demo mode**:
pick **SN Desk (demo, invented data)** in VS Code or run `python SNDesk.py --demo`. Every company (`NVRA`, `HLCN`,
`ZELV`, …), price, insider trade, news item, fund and macro number in it is invented. Demo mode never touches the
network, never reads your `config.toml` or API keys, and uses its own throw-away database in `data/demo/`. It opens at
http://localhost:8051, so the layouts you saved for your real terminal stay untouched. Real tickers are refused. A few
panels that only make sense with real outside data (Norway, International, Factors, the AI analyst, bond search) say
so instead of showing numbers. Demo mode is for looking around, not for research.

`--synthetic` is the older, smaller cousin: it only swaps the prices for random ones and leaves everything else live.

## 2. Using the terminal

Type in the orange command line (press `/` to focus it), then press Enter (= `<GO>`).

| You type | What happens |
|---|---|
| `AAPL` | AAPL becomes the active security. Every **linked** panel (⛓) updates |
| `AAPL GP 5Y` | Price chart. Other functions: `DES` `N` `INSIDERS` `ANR` `FA` `OPT` `SI` `RISK` `SENT` `PEERS` `CF` `AI` |
| `SPY REPORT` | One-click report as HTML and PDF |
| `COMP AAPL MSFT NVDA 1Y` | Compare stocks: rebased performance, valuation, correlation |
| `BUY 100 AAPL` · `SELL 50 AAPL LMT 250 GTC` · `BUY 10 NVDA STP 140 breakout entry` | Paper orders. Any text at the end is saved in the journal |
| `CANCEL 12` · `CLOSE AAPL` | Cancel an order, or close a position |
| `SCREEN 3+ insider buys in 30 days, market cap over $1B` | Screener that understands plain English or pandas expressions |
| `INSFEED` · `CLUSTER` · `CONGRESS` · `13F BERKSHIRE` · `HDS` | Insider and ownership panels |
| `CURVE` · `CREDIT` · `MACRO` · `FRED DGS10` · `NORWAY` · `INTL` | Macro and fixed income |
| `PORT` · `BLOT` · `JRNL` · `JSTATS` · `REPLAY 2026-10-30 AAPL` | Paper trading |
| `BT` · `PRISK` · `OPTIMIZE` · `FACTORS` · `STRESS` · `ALERTS` · `BRIEF` | Analysis tools |
| `LAYOUT SAVE morning` · `LAYOUT LOAD morning` | Saved layouts (also shown as tabs at the top) |
| `HELP` · `DQ` · `SETTINGS` · `PLUGINS` | Help, data-quality dashboard, configured keys, panel list |

**Keyboard:** `/` or `Ctrl+K` command line · `↑/↓` history · `Tab` complete · `Alt+1…9` focus panel ·
`Alt+W` close · `Alt+R` refresh · `Alt+L` link/unlink · `Alt+S` save layout · `Alt+[` `Alt+]` switch layout ·
`Alt+N` add panel · `Alt+T` light/dark theme. You can also just start typing: keystrokes go to the command line.

Click any yellow ticker in any table to make it the active security.

## 3. What is built, mapped to the master list

**1 Foundation.** VS Code project with launch configs and tasks. Local SQLite database (`data/sndesk.db`).
APScheduler background jobs. Keys live in `config.toml`, never in code. The `Broker` interface
(`sndesk/broker/base.py`) has one implementation, the simulated broker. The `MarketData` interface
(`marketdata/base.py`) has live providers (Yahoo, Alpaca, Tiingo, Polygon, Twelve Data, Alpha Vantage, Stooq),
a cached layer and a point-in-time historical layer. Every order and fill is logged to `data/logs/orders.log`.
Data-quality dashboard: `DQ`. Plugin system: see §5.

**2 Paper trading.** Configurable starting cash and balance history. Market, limit, stop and stop-limit orders
with the full lifecycle (pending → partial → filled / cancelled / rejected / expired). Positions track average
cost and realized/unrealized P&L. Costs include commission, spread, slippage, square-root impact and a cap on
volume participation, which produces partial fills. Also: order blotter, trade journal with a "why" note,
setups and mistake tags. No shorting or margin; such orders are rejected. Replay mode (`REPLAY`) replays a past
day bar by bar.

**3 Insider and ownership.** Live SEC Form 4 feed with filters for ticker, buy/sell, size and role. Net buying
over 30 and 90 days. Noise filtering removes grants, exercises, tax withholding, gifts, tiny buys, offering
participation, 10b5-1 sales and exercise-and-sell. Insider scoring shows each insider's hit rate against SPY.
Also: cluster-buy detection, a congress tracker (House Clerk, Senate eFD, and Quiver if you have a key),
13D/13G filings, a 13F whale tracker with quarter-over-quarter changes (CUSIPs mapped to tickers via OpenFIGI),
FINRA short-sale volume, short interest, a squeeze score and unusual options activity.

**4 Research.** News from Finnhub, Alpaca REST and websocket, Yahoo and RSS, plus SEC 8-K filings. Analyst
ratings with trend, targets, upgrades/downgrades and consensus change. Comparison view and fundamentals with
ratios. Earnings calendar and economic calendar (FRED). Market overview: sector heatmap, movers, world indices,
FX, commodities, futures and crypto. Sentiment from news tone, Reddit, StockTwits, GDELT and Google Trends.
Peer and supply-chain map. AI analyst: 10-K/10-Q summaries, risk-factor diff, call summaries and plain-English
questions.

**5 Reports.** `REPORT` builds a one-click HTML and PDF report. The morning brief runs on weekdays at 07:30 and
is sent through your configured channels.

**6 Analysis.** Screener with presets. Risk metrics: volatility, beta, drawdown, Sharpe/Sortino, VaR/CVaR.
Portfolio correlation, risk attribution and optimization (max-Sharpe, min-variance, risk-parity, efficient
frontier). Factor regression on ETF proxies. Historical stress tests (2008, COVID, 2022 and more). Backtester
(next-open fills, point-in-time insider data, split and dividend handling, delisting, walk-forward, same cost
model). Journal analytics. Alerts via Telegram, Discord, e-mail and the terminal. Jupyter notebook.

**7 Macro and fixed income.** Treasury curve with comparisons and curve spreads. ICE BofA credit spreads by
rating bucket. Manual credit-rating register. OpenFIGI bond screener. Options chains, futures, FX and crypto.
Norway: Norges Bank, SSB, Oslo Børs NewsWeb. International: ECB, IMF, World Bank, OECD.

**8 Terminal feel.** Command line, linked panels, saved layouts, dark dense theme, keyboard-first navigation
and a ticker tape.

## 4. API keys (all optional)

Keys go in `config.toml`, which is git-ignored. **Never commit it and never paste keys into code or issues.**

Without any keys you still get Yahoo prices, fundamentals, analyst data and options. You also get SEC data
(once the e-mail is set), FRED series, the Treasury curve, FINRA, CoinGecko, Norges Bank, ECB, IMF, World Bank,
GDELT and RSS. Free keys add more:

* **Finnhub:** better news, the full-market earnings calendar and peers
* **FRED:** the economic release calendar
* **Alpaca:** live news websocket and an alternative price feed
* **Anthropic:** the AI analyst. When you use it, text from SEC filings and your questions is sent to Anthropic
* **Reddit:** sentiment
* **Telegram / Discord / SMTP:** phone alerts

Free tiers and terms change, so check each provider before you rely on it. Yahoo/yfinance is unofficial and
can break. If it does, switch `[market_data] provider`. [DATA_SOURCES.md](DATA_SOURCES.md) lists every source, how it
is accessed and what to watch out for. In particular, **Senate eFD is off by default**: its site requires you to
accept terms of use yourself (`[sources] senate_efd_accept_terms`). Do not publish the data, database or reports.

## 5. Writing a plugin

Make a `.py` file in `plugins/`, then restart. Its commands work immediately.
**Plugins run arbitrary Python on your computer, so only use plugins you have read and trust.**

```python
from sndesk import view as v
from sndesk.plugins import panel

@panel("my_panel", "My Panel", commands=["MINE"], needs_ticker=True)
def my_panel(ctx):
    bars = ctx.s.md.get_bars(ctx.ticker, period="6mo")
    return v.view(f"{ctx.ticker} mine", v.line_chart({"Close": bars["close"]}), v.table(bars.tail(10)))
```

Views are made of blocks: `kv`, `table`, `line_chart`, `bar_chart`, `candles`, `heatmap`, `matrix`, `graph`,
`form`, `buttons` and `text`. The browser renders them, so a panel needs no JavaScript. Forms call functions
decorated with `@action`.

## 6. Honest limitations

* This is a research tool. Its numbers come from free sources that can be delayed, wrong or rate-limited.
  Check anything important before acting on it.
* Congress PDFs (House) are parsed best-effort, and scanned PDFs yield no rows. Oslo Børs NewsWeb has no
  documented API. Both may need fixing if the sites change.
* Backtests over today's S&P 100 list have survivorship bias. The engine warns you. Pass a point-in-time
  membership CSV with `load_universe_file` for unbiased tests.
* Agency credit ratings and earnings-call transcripts are licensed data. Enter ratings by hand and paste
  transcripts into the AI panel.
* Out of scope by design: live trading with real money, licensed data from commercial terminal vendors, chat, and letting other
  people trade.

## 7. Privacy and security

The terminal runs only on your own computer (`127.0.0.1`), has no login and refuses to start on any other address
unless you set `[app] allow_remote = true`, which you should not do. It sends no telemetry, loads nothing from other
websites, and rejects requests from other web pages. See [SECURITY.md](SECURITY.md).

## 8. Command-line tools

```
python SNDesk.py --demo                demo mode: invented companies, prices, insiders, news (no network)
python SNDesk.py --synthetic           random prices only, everything else live
python SNDesk.py --demo report NVRA    sample report built from invented data
python SNDesk.py report NVDA           report to data/reports
python SNDesk.py brief --send          morning brief now
python SNDesk.py backtest momentum AAPL MSFT NVDA AMZN GOOGL --start 2016-01-01
python SNDesk.py refresh screener      fill screener metrics (S&P 100 + watchlist, a few minutes)
python SNDesk.py test                  run the tests
```
