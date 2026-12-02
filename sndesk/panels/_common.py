"""Helpers shared by the built-in panels."""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

from .. import view as v

log = logging.getLogger(__name__)
_jobs: dict[str, dict] = {}


def attempt(fn: Callable[[], Any], label: str, default: Any = None) -> tuple[Any, dict | None]:
    """Run fn; on failure return (default, error block) instead of raising."""
    try:
        return fn(), None
    except Exception as exc:
        log.info("%s failed: %s", label, exc)
        return default, v.error(f"{label}: {exc}")


def need_ticker(ctx) -> dict | None:
    if not ctx.ticker:
        return v.view("No ticker", v.notice("Type a ticker in the command line (e.g. AAPL) to load this panel."))
    return None


def background(name: str, fn: Callable[[], Any]) -> str:
    """Run a slow job in a thread once at a time; returns a status message."""
    job = _jobs.get(name)
    if job and job["thread"].is_alive():
        return f"{name} is already running…"

    def run():
        try:
            _jobs[name]["result"] = fn()
            _jobs[name]["error"] = None
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            log.exception("background job %s failed", name)
            _jobs[name]["error"] = str(exc)

    t = threading.Thread(target=run, daemon=True, name=f"job-{name}")
    _jobs[name] = {"thread": t, "result": None, "error": None}
    t.start()
    return f"{name} started in the background - refresh the panel in a minute."


def job_status(name: str) -> dict | None:
    j = _jobs.get(name)
    if not j:
        return None
    return {"running": j["thread"].is_alive(), "result": j["result"], "error": j["error"]}


def period_arg(ctx, default: str = "1y") -> str:
    valid = {"1d", "5d", "1mo", "3mo", "6mo", "ytd", "1y", "2y", "5y", "10y", "max"}
    for a in ctx.args:
        a2 = a.lower().replace("m", "mo") if a.lower().endswith("m") and not a.lower().endswith("mo") else a.lower()
        if a2 in valid:
            return a2
        if a.lower() in valid:
            return a.lower()
    return ctx.param("period", default)
