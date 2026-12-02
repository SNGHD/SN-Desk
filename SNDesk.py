"""SN Desk - personal trading research terminal (paper money only).

Run from VS Code (F5) or a terminal:

    python SNDesk.py                 start the terminal and open the browser
    python SNDesk.py --synthetic     start with offline synthetic prices only
    python SNDesk.py --demo          start on invented data (fake companies, prices, insiders); no network,
                                     ignores your config.toml and keys; good for screenshots
    python SNDesk.py report SPY      build a one-click report (HTML + PDF)
    python SNDesk.py brief --send    build the morning brief and send it
    python SNDesk.py backtest sma_cross AAPL MSFT --start 2018-01-01
    python SNDesk.py refresh screener|insiders|congress
    python SNDesk.py test            run the test suite
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def ensure_config() -> Path:
    cfg = ROOT / "config.toml"
    if not cfg.exists():
        shutil.copy(ROOT / "config.example.toml", cfg)
        print("Created config.toml from config.example.toml - add your SEC e-mail and API keys there.")
    return cfg


def make_services(args):
    from sndesk.config import load_config
    from sndesk.services import Services

    if getattr(args, "demo", False):
        from sndesk import demo
        cfg = demo.demo_config(ROOT, getattr(args, "port", None))
        demo.fresh_database(cfg)
        return Services(cfg, demo=True)
    overrides = {}
    if getattr(args, "synthetic", False):
        overrides["market_data"] = {"provider": "synthetic"}
        overrides["paper"] = {"fill_when_market_closed": True}
    if getattr(args, "port", None):
        overrides.setdefault("app", {})["port"] = args.port
    return Services(load_config(ROOT / "config.toml", overrides=overrides))


def cmd_serve(args) -> None:
    import uvicorn

    from sndesk.web.app import create_app

    s = make_services(args)
    host = s.cfg.get("app.host", "127.0.0.1")
    port = int(s.cfg.get("app.port", 8050))
    if host not in ("127.0.0.1", "localhost", "::1") and not s.cfg.get("app.allow_remote", False):
        raise SystemExit(f"Refusing to listen on {host!r}: the terminal has no login and would be open to your "
                         "network. Use 127.0.0.1, or set [app] allow_remote = true if you really know what you are doing.")
    app = create_app(s, start_scheduler=not args.no_scheduler)
    url = f"http://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}"
    print(f"\n  SN Desk terminal -> {url}\n  prices: {s.md.name} · data: {s.cfg.data_dir}\n  Ctrl+C to stop")
    if s.demo:
        print("  DEMO MODE: every company, price, person and number is invented. No network, no keys, own database.\n")
    else:
        print("  Research and paper trading only - not investment advice. Third-party data is for personal use;\n"
              "  see DATA_SOURCES.md and DISCLAIMER.md.\n")
    if s.cfg.get("app.open_browser", True) and not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=host, port=port, log_level="warning")


def cmd_report(args) -> None:
    from sndesk.reports import report

    s = make_services(args)
    res = report.generate(s, args.ticker, pdf=not args.no_pdf)
    print(f"HTML: {res['html']}")
    if res["pdf"]:
        print(f"PDF:  {res['pdf']}")
    for k, v in res["errors"].items():
        print(f"  gap - {k}: {v}")


def cmd_brief(args) -> None:
    from sndesk.reports import brief

    s = make_services(args)
    res = brief.run(s, send=args.send)
    print(f"Brief: {res['html']}")
    if res["sent"]:
        print(f"Sent: {res['sent']}")


def cmd_backtest(args) -> None:
    from sndesk.backtest import STRATEGIES, BacktestEngine, insider_events_frame

    s = make_services(args)
    params = json.loads(args.params) if args.params else {}
    events = {"insider_buys": insider_events_frame(s.db)} if args.strategy == "insider_cluster" else {}
    eng = BacktestEngine(s.md, args.start, args.end, universe=[x.upper() for x in args.symbols], costs=s.costs,
                         events=events)
    res = eng.run(STRATEGIES[args.strategy](**params))
    for w in res.warnings:
        print("warning:", w)
    print(res.summary_table().to_string(index=False))


def cmd_refresh(args) -> None:
    s = make_services(args)
    if args.what == "screener":
        from sndesk.analytics import screener
        print(f"refreshed {screener.refresh_universe(s)} symbols")
    elif args.what == "insiders":
        print(f"new Form 4 filings: {s.edgar.ingest_current_form4(100)}")
    elif args.what == "congress":
        from sndesk.sources.congress import Congress
        print(Congress(s.http, s.cfg, s.db).refresh())


def cmd_test(_args) -> None:
    import pytest
    raise SystemExit(pytest.main([str(ROOT / "tests"), "-q"]))


def main(argv: list[str] | None = None) -> None:
    ensure_config()
    ap = argparse.ArgumentParser(prog="SN Desk", description="SN Desk trading research terminal")
    ap.add_argument("--synthetic", action="store_true", help="offline synthetic prices (never use for decisions)")
    ap.add_argument("--demo", action="store_true",
                    help="run on invented data: fake companies, prices, insiders, news (no network, ignores your keys)")
    sub = ap.add_subparsers(dest="cmd")
    sp = sub.add_parser("serve", help="start the terminal (default)")
    for p in (ap, sp):
        p.add_argument("--port", type=int, default=None)
        p.add_argument("--no-browser", action="store_true")
        p.add_argument("--no-scheduler", action="store_true")
    r = sub.add_parser("report", help="one-click report")
    r.add_argument("ticker")
    r.add_argument("--no-pdf", action="store_true")
    b = sub.add_parser("brief", help="morning brief")
    b.add_argument("--send", action="store_true")
    bt = sub.add_parser("backtest", help="run a backtest")
    bt.add_argument("strategy", choices=["buy_and_hold", "sma_cross", "momentum", "insider_cluster"])
    bt.add_argument("symbols", nargs="+")
    bt.add_argument("--start", default="2018-01-01")
    bt.add_argument("--end", default=None)
    bt.add_argument("--params", default=None, help='JSON, e.g. \'{"fast": 20, "slow": 100}\'')
    rf = sub.add_parser("refresh", help="refresh a data set now")
    rf.add_argument("what", choices=["screener", "insiders", "congress"])
    sub.add_parser("test", help="run the tests")
    args = ap.parse_args(argv)
    {"report": cmd_report, "brief": cmd_brief, "backtest": cmd_backtest, "refresh": cmd_refresh,
     "test": cmd_test}.get(args.cmd, cmd_serve)(args)


if __name__ == "__main__":
    main()
