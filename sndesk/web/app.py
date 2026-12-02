"""FastAPI server for the terminal UI (runs locally on 127.0.0.1)."""
from __future__ import annotations

import asyncio
import json
import logging
import traceback
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from .. import view as v
from ..plugins import ACTIONS, PANELS, PanelContext, load_plugins
from ..services import Services
from ..util import iso, jsonable, market_status
from . import commands

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"

DEFAULT_LAYOUTS = {
    "Main": {"ticker": "AAPL", "panels": [
        {"id": "des", "linked": True}, {"id": "chart", "linked": True}, {"id": "insiders", "linked": True},
        {"id": "news", "linked": True}, {"id": "portfolio"}, {"id": "world_indices"}]},
    "Trading": {"ticker": "SPY", "panels": [
        {"id": "portfolio"}, {"id": "ticket", "linked": True}, {"id": "chart", "linked": True}, {"id": "blotter"},
        {"id": "journal_stats"}, {"id": "balance"}]},
    "Insiders": {"ticker": "AAPL", "panels": [
        {"id": "form4_feed"}, {"id": "clusters"}, {"id": "insiders", "linked": True}, {"id": "congress", "linked": True},
        {"id": "whales"}]},
    "Research": {"ticker": "MSFT", "panels": [
        {"id": "des", "linked": True}, {"id": "analysts", "linked": True}, {"id": "fundamentals", "linked": True},
        {"id": "sentiment", "linked": True}, {"id": "ai", "linked": True}]},
    "Markets": {"ticker": "SPY", "panels": [
        {"id": "overview"}, {"id": "movers"}, {"id": "earnings"}, {"id": "economic"}]},
    "Macro": {"ticker": "SPY", "panels": [
        {"id": "curve"}, {"id": "credit"}, {"id": "macro"}, {"id": "norway"}]},
}


def create_app(services: Services, start_scheduler: bool = True) -> FastAPI:
    loaded = load_plugins(services.plugins_dir)
    log.info("loaded %d panels from %s", len(PANELS), ", ".join(loaded))

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_scheduler:
            services.start_scheduler()
        yield
        services.shutdown()

    app = FastAPI(title="SN Desk", version=__version__, lifespan=lifespan)

    # --- Local-only hardening -------------------------------------------------------------------
    # The terminal has no login, so it must only answer the person sitting at this computer:
    #  * Host check  - blocks DNS-rebinding (a web page re-pointing its own name at 127.0.0.1)
    #  * Origin and Sec-Fetch-Site checks - block other web pages from sending commands (e.g. paper orders)
    #    to http://localhost:<port> from the user's browser
    #  * CSP and friends - the UI loads nothing from other sites and cannot be framed
    allowed_hosts = {"localhost", "127.0.0.1", "[::1]", "::1", str(services.cfg.get("app.host", "127.0.0.1")).lower()}
    allowed_hosts |= {str(h).lower() for h in (services.cfg.get("app.allowed_hosts", []) or [])}
    csp = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
           "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
           "frame-ancestors 'none'")

    @app.middleware("http")
    async def local_guard(request: Request, call_next):
        host_header = request.headers.get("host", "").lower()
        hostname = (urlsplit("//" + host_header).hostname or "")
        if hostname not in {h.strip("[]") for h in allowed_hosts}:
            return JSONResponse({"detail": "Host not allowed (set [app] allowed_hosts to permit it)"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and origin != "null" and urlsplit(origin).netloc.lower() != host_header:
            return JSONResponse({"detail": "Cross-origin request refused"}, status_code=403)
        if origin == "null" or request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
            return JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
        resp = await call_next(request)
        resp.headers.setdefault("Content-Security-Policy", csp)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("Cache-Control", "no-store") if request.url.path.startswith("/api/") else None
        return resp
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    s = services

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (STATIC / "index.html").read_text(encoding="utf-8")

    @app.get("/reports/{name}")
    def report_file(name: str):
        path = (s.reports_dir / name).resolve()
        if path.parent != s.reports_dir.resolve() or not path.exists():
            raise HTTPException(404)
        return FileResponse(path)

    @app.get("/api/meta")
    def meta():
        layouts = {r["name"]: json.loads(r["data"]) for r in s.db.query("SELECT name, data FROM layouts ORDER BY name")}
        defaults = DEFAULT_LAYOUTS
        if s.demo:
            from ..demo import default_layouts
            defaults = default_layouts(DEFAULT_LAYOUTS)
        return {"version": __version__, "panels": [p.describe() for p in PANELS.values()],
                "provider": s.md.name, "synthetic": s.md.name == "synthetic", "demo": bool(s.demo),
                "watchlist": s.watchlist(),
                "layouts": layouts or defaults, "default_layouts": list(DEFAULT_LAYOUTS),
                "last_layout": s.db.kv_get("last_layout"), "sec_ok": s.cfg.sec_user_agent_ok,
                "market": market_status(), "completions": commands.completions("")}

    @app.get("/api/cmd")
    def cmd(q: str, ticker: str | None = None):
        res = commands.parse(s, q, ticker)
        if res["action"] == "do" and not res.get("confirm"):
            return _run_action(res["name"], res["payload"])
        return res

    @app.get("/api/complete")
    def complete(q: str = ""):
        words = commands.completions(q.split()[-1] if q.split() else "")
        tickers = []
        if q and len(q.split()) == 1 and s.cfg.sec_user_agent_ok:
            try:
                tickers = [f"{t['ticker']}  {t['title']}" for t in s.edgar.search(q, 8)]
            except Exception:
                pass
        return {"commands": words, "tickers": tickers}

    @app.get("/api/panel/{pid}")
    def get_panel(pid: str, ticker: str | None = None, args: str = "[]", params: str = "{}"):
        spec = PANELS.get(pid)
        if not spec:
            raise HTTPException(404, f"no panel {pid}")
        from ..demo import OFF as demo_off
        try:
            if s.demo and pid in demo_off:
                out = v.view(spec.title, v.notice(demo_off[pid]))
                out.setdefault("meta", {})["generated"] = iso()
                out["panel"] = spec.describe()
                return JSONResponse(jsonable(out))
            ctx = PanelContext(services=s, ticker=(ticker or "").upper() or None, args=json.loads(args or "[]"),
                               params=json.loads(params or "{}"))
            out = spec.func(ctx)
        except Exception as exc:
            log.exception("panel %s failed", pid)
            out = v.view(spec.title, v.error(f"{type(exc).__name__}: {exc}"),
                         v.text(traceback.format_exc(limit=4), cls="muted small"))
        out.setdefault("meta", {})["generated"] = iso()
        out["panel"] = spec.describe()
        return JSONResponse(jsonable(out))

    def _run_action(name: str, payload: dict):
        spec = ACTIONS.get(name)
        if not spec:
            raise HTTPException(404, f"no action {name}")
        try:
            res = spec.func(s, payload or {}) or {}
            res.setdefault("ok", True)
        except Exception as exc:
            log.info("action %s failed: %s", name, exc)
            res = {"ok": False, "message": f"{exc}"}
        res["action"] = "result"
        return JSONResponse(jsonable(res))

    @app.post("/api/action/{name}")
    async def post_action(name: str, request: Request):
        try:
            payload = await request.json()
        except Exception:
            payload = {}
        return await asyncio.to_thread(_run_action, name, payload)

    @app.post("/api/layouts/{name}")
    async def save_layout(name: str, request: Request):
        data = await request.json()
        s.db.execute("INSERT OR REPLACE INTO layouts(name, data, updated_at) VALUES(?,?,?)",
                     (name, json.dumps(data), iso()))
        s.db.kv_set("last_layout", name)
        return {"ok": True, "message": f"Layout '{name}' saved"}

    @app.delete("/api/layouts/{name}")
    def delete_layout(name: str):
        s.db.execute("DELETE FROM layouts WHERE name=?", (name,))
        return {"ok": True, "message": f"Layout '{name}' deleted"}

    @app.post("/api/last_layout/{name}")
    def last_layout(name: str):
        s.db.kv_set("last_layout", name)
        return {"ok": True}

    @app.get("/api/tape")
    def tape():
        syms = s.watchlist()
        qs = s.md.get_quotes(syms) if syms else {}
        return {"market": market_status(), "provider": s.md.name,
                "quotes": [{"symbol": k, "last": q.last, "change_pct": q.change_pct} for k, q in qs.items()],
                "feeds": {st: sum(1 for f in s.feeds.status() if f["state"] == st) for st in ("fresh", "degraded", "stale", "error")}}

    @app.get("/api/events")
    async def events(request: Request):
        queue: asyncio.Queue = asyncio.Queue(maxsize=200)
        loop = asyncio.get_running_loop()

        def push(item):
            try:
                queue.put_nowait(item)
            except asyncio.QueueFull:
                pass

        def cb(kind, data):
            loop.call_soon_threadsafe(push, (kind, data))

        s.bus.subscribe(cb)

        async def gen():
            try:
                yield "retry: 3000\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        kind, data = await asyncio.wait_for(queue.get(), timeout=15)
                        yield f"event: {kind}\ndata: {json.dumps(jsonable(data))}\n\n"
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
            finally:
                s.bus.unsubscribe(cb)

        return StreamingResponse(gen(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
