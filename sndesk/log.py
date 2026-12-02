"""Logging: console + rotating app log + a dedicated order/fill audit log."""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONFIGURED = False


def setup_logging(log_dir: Path, level: int = logging.INFO) -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    root = logging.getLogger()
    root.setLevel(level)
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    app_file = RotatingFileHandler(log_dir / "app.log", maxBytes=5_000_000, backupCount=5, encoding="utf-8")
    app_file.setFormatter(fmt)
    root.addHandler(app_file)

    # Every order event and fill is written here (append-only audit trail).
    orders = logging.getLogger("sndesk.orders")
    orders_file = RotatingFileHandler(log_dir / "orders.log", maxBytes=10_000_000, backupCount=20, encoding="utf-8")
    orders_file.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    orders.addHandler(orders_file)

    for noisy in ("urllib3", "yfinance", "peewee", "apscheduler.executors.default", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _CONFIGURED = True


order_log = logging.getLogger("sndesk.orders")
