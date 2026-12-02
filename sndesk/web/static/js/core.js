/* SN Desk terminal: panels, linking, command line, layouts, keyboard, live events. */
(function () {
  const $ = (s) => document.querySelector(s);
  const S = {
    meta: null, specs: {}, cmdIndex: {}, active: null, panels: [], focus: null, layout: "Main", layouts: {},
    seq: 0, history: [], hIdx: -1, playing: new Map(), sugg: [], suggIdx: -1,
  };
  const ls = {
    get(k, d) { try { const v = localStorage.getItem("sn." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem("sn." + k, JSON.stringify(v)); } catch { /* storage unavailable */ } },
  };
  const api = {
    async get(url, signal) {
      const r = await fetch(url, { signal });
      if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
      return r.json();
    },
    async post(url, body) {
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
      if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
      return r.json();
    },
  };

  function toast(msg, kind = "ok", ms = 5000) {
    const t = document.createElement("div");
    t.className = "toast " + (kind === "ok" ? "" : kind);
    t.textContent = msg;
    $("#toasts").appendChild(t);
    setTimeout(() => t.remove(), ms);
    status(msg.split("\n")[0]);
  }
  function status(msg) { $("#status").textContent = msg; }

  /* ================================================================ Panel */
  class Panel {
    constructor(cfg) {
      this.uid = ++S.seq;
      this.id = cfg.id;
      const spec = this.spec;
      this.linked = cfg.linked ?? spec.needs_ticker;
      this.ticker = cfg.ticker || null;
      this.args = cfg.args || [];
      this.params = cfg.params || {};
      this.size = cfg.size || spec.size || "m";
      this.el = document.createElement("section");
      this.el.className = `panel ${this.size}`;
      this.el.innerHTML = `<div class="ph"><span class="num"></span><span class="ph-title"></span><span class="tk"></span>
        <button class="lnk" title="Link to active ticker (Alt+L)">⛓</button><button class="rf" title="Refresh (Alt+R)">⟳</button>
        <button class="sz" title="Resize">◱</button><button class="cl" title="Close (Alt+W)">✕</button></div>
        <div class="pb"></div><div class="pmeta"><span class="src"></span><span class="gen"></span></div>`;
      this.body = this.el.querySelector(".pb");
      this.el.addEventListener("mousedown", () => setFocus(this));
      this.el.querySelector(".cl").addEventListener("click", (e) => { e.stopPropagation(); closePanel(this); });
      this.el.querySelector(".rf").addEventListener("click", () => this.load());
      this.el.querySelector(".lnk").addEventListener("click", () => this.toggleLink());
      this.el.querySelector(".sz").addEventListener("click", () => this.cycleSize());
      this.ctl = {
        action: (name, payload) => runAction(name, payload, this),
        setParams: (p) => { this.params = { ...this.params, ...p }; this.load(); persist(); },
        command: (c) => runCommand(c),
        ticker: (t) => setActive(t, true),
        autoplay: (btn, item) => toggleAutoplay(this, btn, item),
        isPlaying: (item) => !!item.autoplay && S.playing.has(this.uid),
      };
      if (spec.refresh > 0) {
        this.timer = setInterval(() => {
          if (document.hidden || this.body.contains(document.activeElement)) return;
          this.load(true);
        }, Math.max(10, spec.refresh) * 1000);
      }
      this.updateHeader();
    }
    get spec() { return S.specs[this.id] || { title: this.id, refresh: 0, size: "m", needs_ticker: false }; }
    get effTicker() { return this.linked ? S.active : this.ticker; }
    updateHeader(title) {
      this.el.querySelector(".ph-title").textContent = title || this.spec.title;
      const t = this.effTicker;
      this.el.querySelector(".tk").textContent = t && (this.spec.needs_ticker || this.linked || this.ticker) ? t : "";
      this.el.querySelector(".lnk").classList.toggle("linked", this.linked);
    }
    toggleLink() {
      if (this.linked) { this.ticker = S.active; this.linked = false; }
      else { this.linked = true; }
      this.updateHeader(); this.load(); persist();
      status(this.linked ? "Panel linked to the active ticker" : `Panel pinned to ${this.ticker || "no ticker"}`);
    }
    cycleSize() {
      const order = ["s", "m", "l", "xl"];
      this.el.classList.remove(this.size);
      this.size = order[(order.indexOf(this.size) + 1) % order.length];
      this.el.classList.add(this.size);
      persist();
    }
    async load(quiet) {
      if (this.ctrl) this.ctrl.abort();
      this.ctrl = new AbortController();
      this.el.classList.add("loading");
      const q = new URLSearchParams({ args: JSON.stringify(this.args || []), params: JSON.stringify(this.params || {}) });
      if (this.effTicker) q.set("ticker", this.effTicker);
      try {
        const v = await api.get(`/api/panel/${this.id}?${q}`, this.ctrl.signal);
        Render.view(this.body, v, this.ctl);
        this.updateHeader(v.title);
        const m = v.meta || {};
        this.el.querySelector(".src").textContent = [m.source, m.note].filter(Boolean).join(" · ");
        this.el.querySelector(".gen").textContent = m.generated ? F.datetime(m.generated).slice(11) : "";
      } catch (err) {
        if (err.name === "AbortError") return;
        if (!quiet) this.body.innerHTML = `<div class="txt error">Could not load panel: ${F.esc(err.message)}</div>`;
      } finally {
        this.el.classList.remove("loading");
      }
    }
    destroy() { clearInterval(this.timer); stopAutoplay(this); if (this.ctrl) this.ctrl.abort(); this.el.remove(); }
    toJSON() { return { id: this.id, linked: this.linked, ticker: this.ticker, args: this.args, params: this.params, size: this.size }; }
  }

  function renumber() { S.panels.forEach((p, i) => { p.el.querySelector(".num").textContent = i + 1; }); }
  function setFocus(p) {
    S.panels.forEach((x) => x.el.classList.toggle("focus", x === p));
    S.focus = p;
  }
  function addPanel(cfg, atTop = false) {
    if (!S.specs[cfg.id]) { toast(`Unknown panel ${cfg.id}`, "err"); return null; }
    const p = new Panel(cfg);
    const grid = $("#grid");
    if (atTop && grid.firstChild) { grid.insertBefore(p.el, grid.firstChild); S.panels.unshift(p); }
    else { grid.appendChild(p.el); S.panels.push(p); }
    renumber();
    p.load();
    return p;
  }
  function closePanel(p) {
    p.destroy();
    S.panels = S.panels.filter((x) => x !== p);
    if (S.focus === p) S.focus = null;
    renumber(); persist();
  }
  function openPanel(id, { args = [], params = {}, linked, ticker } = {}) {
    const spec = S.specs[id];
    if (!spec) return toast(`Unknown panel ${id}`, "err");
    const reuse = S.panels.find((p) => p.id === id && (p.linked || !spec.needs_ticker) && (linked !== false));
    if (reuse) {
      reuse.args = args;
      reuse.params = params;
      if (ticker && !reuse.linked) reuse.ticker = ticker;
      reuse.load(); setFocus(reuse);
      reuse.el.scrollIntoView({ behavior: "smooth", block: "nearest" });
      persist();
      return reuse;
    }
    const p = addPanel({ id, args, params, linked: linked ?? spec.needs_ticker, ticker }, true);
    if (p) { setFocus(p); window.scrollTo({ top: 0, behavior: "smooth" }); persist(); }
    return p;
  }

  /* ============================================================ ticker */
  function setActive(t, openDefault) {
    if (!t) return;
    t = t.toUpperCase();
    const changed = t !== S.active;
    S.active = t;
    $("#activeTicker").textContent = t;
    ls.set("active", t);
    const linked = S.panels.filter((p) => p.linked);
    if (changed) linked.forEach((p) => { p.updateHeader(); p.load(); });
    if (openDefault && !linked.length) { openPanel("chart"); openPanel("des"); }
    status(`${t} is the active security - ${linked.length} linked panel(s)`);
    persist();
  }

  /* ============================================================ actions */
  async function runAction(name, payload, panel) {
    status(`Running ${name}…`);
    try {
      const res = await api.post(`/api/action/${name}`, payload);
      handleResult(res, panel);
      return res;
    } catch (err) {
      toast(`${name}: ${err.message}`, "err");
    }
  }
  function handleResult(res, panel) {
    if (res.message) {
      if (res.quiet && res.ok !== false) status(res.message);
      else toast(res.message, res.ok === false ? "err" : "ok");
    }
    if (res.refresh === "all") S.panels.forEach((p) => p.load(true));
    else if (Array.isArray(res.refresh)) S.panels.filter((p) => res.refresh.includes(p.id)).forEach((p) => p.load(true));
    if (res.open) {
      if (res.open.ticker && res.open.ticker !== S.active) setActive(res.open.ticker, false);
      openPanel(res.open.panel, { params: res.open.params || {}, args: res.open.args || [] });
    }
    if (res.url) window.open(res.url, "_blank", "noopener");
    if (res.stop_autoplay && panel) stopAutoplay(panel);
  }
  function stopAutoplay(panel) {
    const t = S.playing.get(panel.uid);
    if (t) { clearInterval(t); S.playing.delete(panel.uid); }
    panel.el.querySelectorAll(".btns button.playing").forEach((b) => b.classList.remove("playing"));
  }
  function toggleAutoplay(panel, btn, item) {
    if (S.playing.has(panel.uid)) { stopAutoplay(panel); status("Auto-play stopped"); return; }
    let busy = false;
    const tick = async () => {
      if (busy) return;
      busy = true;
      try {
        const res = await api.post(`/api/action/${item.action}`, item.payload || {});
        if (res.ok === false) { stopAutoplay(panel); toast(res.message, "err"); return; }
        handleResult({ ...res, message: null }, panel);
        status(res.message || "");
        if (res.stop_autoplay) stopAutoplay(panel);
      } finally { busy = false; }
    };
    S.playing.set(panel.uid, setInterval(tick, item.autoplay || 1500));
    btn.classList.add("playing");
    status("Auto-play running - click again to stop");
  }

  /* ============================================================ command line */
  async function runCommand(q) {
    q = (q || "").trim();
    if (!q) return;
    S.history = [q, ...S.history.filter((h) => h !== q)].slice(0, 100);
    ls.set("history", S.history);
    S.hIdx = -1;
    clearTimeout(suggT);
    hideSuggest();
    let res;
    try {
      const u = new URLSearchParams({ q });
      if (S.active) u.set("ticker", S.active);
      res = await api.get(`/api/cmd?${u}`);
    } catch (err) { return toast(err.message, "err"); }
    switch (res.action) {
      case "ticker": setActive(res.ticker, true); break;
      case "open":
        if (res.ticker) setActive(res.ticker, false);
        openPanel(res.panel, { args: res.args || [], linked: res.ticker ? true : undefined });
        break;
      case "message": toast(res.message, res.ok === false ? "err" : "ok"); break;
      case "result": handleResult(res); break;
      case "do": if (!res.confirm || window.confirm(res.confirm)) runAction(res.name, res.payload); break;
      case "layout":
        if (res.op === "save") saveLayout(res.name);
        else if (res.op === "load") loadLayout(res.name);
        else if (["del", "delete", "rm"].includes(res.op)) deleteLayout(res.name);
        else toast("LAYOUT SAVE|LOAD|DEL <name>", "err");
        break;
      default: break;
    }
  }

  const cmd = $("#cmd");
  let suggT = null;
  function hideSuggest() { $("#suggest").hidden = true; S.sugg = []; S.suggIdx = -1; }
  function drawSuggest() {
    const box = $("#suggest");
    if (!S.sugg.length) return hideSuggest();
    box.innerHTML = S.sugg.map((s, i) => `<div class="${i === S.suggIdx ? "sel" : ""}" data-i="${i}"><b>${F.esc(s.word)}</b><span>${F.esc(s.desc)}</span></div>`).join("");
    box.hidden = false;
    box.querySelectorAll("div").forEach((d) => d.addEventListener("mousedown", (e) => { e.preventDefault(); acceptSuggest(+d.dataset.i, true); }));
  }
  function acceptSuggest(i, run) {
    const s = S.sugg[i];
    if (!s) return;
    const parts = cmd.value.trim().split(/\s+/);
    parts[parts.length - 1] = s.word;
    cmd.value = parts.join(" ") + (run ? "" : " ");
    hideSuggest();
    if (run) runCommand(cmd.value);
  }
  cmd.addEventListener("input", () => {
    clearTimeout(suggT);
    const v = cmd.value.trim();
    if (!v) return hideSuggest();
    suggT = setTimeout(async () => {
      if (cmd.value.trim() !== v || document.activeElement !== cmd) return;
      const last = v.split(/\s+/).pop().toUpperCase();
      const words = Object.keys(S.cmdIndex).filter((c) => c.startsWith(last)).slice(0, 10)
        .map((w) => ({ word: w, desc: S.cmdIndex[w] }));
      let tick = [];
      if (v.split(/\s+/).length === 1 && last.length >= 1) {
        try {
          const r = await api.get(`/api/complete?q=${encodeURIComponent(last)}`);
          tick = (r.tickers || []).map((t) => { const [w, ...rest] = t.split("  "); return { word: w, desc: rest.join(" ") }; });
        } catch { /* ignore */ }
      }
      if (cmd.value.trim() !== v) return;
      S.sugg = [...tick.slice(0, 6), ...words].slice(0, 14);
      S.suggIdx = -1;
      drawSuggest();
    }, 140);
  });
  cmd.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      if (S.suggIdx >= 0) acceptSuggest(S.suggIdx, true);
      else runCommand(cmd.value);
      cmd.value = "";
    } else if (e.key === "Tab") {
      e.preventDefault();
      if (S.sugg.length) acceptSuggest(Math.max(0, S.suggIdx), false);
    } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const dir = e.key === "ArrowDown" ? 1 : -1;
      if (!$("#suggest").hidden && S.sugg.length) {
        S.suggIdx = (S.suggIdx + dir + S.sugg.length) % S.sugg.length;
        drawSuggest();
      } else {
        S.hIdx = Math.max(-1, Math.min(S.history.length - 1, S.hIdx - dir));
        cmd.value = S.hIdx >= 0 ? S.history[S.hIdx] : "";
      }
    } else if (e.key === "Escape") { hideSuggest(); cmd.blur(); }
  });
  cmd.addEventListener("blur", () => setTimeout(hideSuggest, 150));
  $("#cmdwrap .go").addEventListener("click", () => { runCommand(cmd.value); cmd.value = ""; });

  /* ============================================================ layouts */
  function renderTabs() {
    const nav = $("#layouts");
    nav.innerHTML = "";
    for (const name of Object.keys(S.layouts)) {
      const b = document.createElement("button");
      b.textContent = name;
      b.className = name === S.layout ? "on" : "";
      b.title = "Load layout (Alt+[ / Alt+])";
      b.addEventListener("click", () => loadLayout(name));
      nav.appendChild(b);
    }
  }
  function loadLayout(name, restore) {
    const L = restore || S.layouts[name];
    if (!L) return toast(`No layout '${name}'`, "err");
    S.panels.forEach((p) => p.destroy());
    S.panels = [];
    S.layout = name;
    if (!S.active) { S.active = L.ticker || "SPY"; $("#activeTicker").textContent = S.active; }
    for (const p of L.panels || []) addPanel(p);
    if (S.panels[0]) setFocus(S.panels[0]);
    renderTabs();
    api.post(`/api/last_layout/${encodeURIComponent(name)}`).catch(() => {});
    persist();
  }
  async function saveLayout(name) {
    name = name || S.layout || "default";
    const data = { ticker: S.active, panels: S.panels.map((p) => p.toJSON()) };
    try {
      const r = await api.post(`/api/layouts/${encodeURIComponent(name)}`, data);
      S.layouts[name] = data;
      S.layout = name;
      renderTabs();
      toast(r.message);
    } catch (err) { toast(err.message, "err"); }
  }
  async function deleteLayout(name) {
    await fetch(`/api/layouts/${encodeURIComponent(name)}`, { method: "DELETE" });
    delete S.layouts[name];
    renderTabs();
    toast(`Layout '${name}' deleted`);
  }
  function persist() {
    ls.set("work", { layout: S.layout, ticker: S.active, panels: S.panels.map((p) => p.toJSON()) });
  }

  /* ============================================================ panel menu */
  function showMenu() {
    const cats = {};
    for (const p of Object.values(S.specs)) (cats[p.category] = cats[p.category] || []).push(p);
    $("#menuBody").innerHTML = Object.entries(cats).map(([c, ps]) => `<h4>${F.esc(c)}</h4>` + ps.map((p) =>
      `<div data-id="${p.id}"><b>${F.esc(p.commands[0] || p.id)}</b>${F.esc(p.title)}</div>`).join("")).join("");
    $("#menuBody").querySelectorAll("div[data-id]").forEach((d) => d.addEventListener("click", () => {
      $("#menu").close(); openPanel(d.dataset.id);
    }));
    $("#menu").showModal();
  }
  $("#addPanel").addEventListener("click", showMenu);

  /* ============================================================ keyboard */
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    const inField = ["input", "textarea", "select"].includes(tag);
    if ((e.key === "/" && !inField) || (e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey))) {
      e.preventDefault(); cmd.focus(); cmd.select(); return;
    }
    if (e.altKey && !e.ctrlKey) {
      const k = e.key.toLowerCase();
      if (/^[1-9]$/.test(e.key) || /^Digit[1-9]$/.test(e.code)) {
        const n = +(e.code.replace("Digit", "") || e.key);
        const p = S.panels[n - 1];
        if (p) { e.preventDefault(); setFocus(p); p.el.scrollIntoView({ behavior: "smooth", block: "nearest" }); }
        return;
      }
      const f = S.focus;
      if (e.code === "KeyW" && f) { e.preventDefault(); closePanel(f); }
      else if (e.code === "KeyR" && f) { e.preventDefault(); f.load(); }
      else if (e.code === "KeyL" && f) { e.preventDefault(); f.toggleLink(); }
      else if (e.code === "KeyS") { e.preventDefault(); saveLayout(window.prompt("Save layout as", S.layout) || null); }
      else if (e.code === "KeyT") { e.preventDefault(); toggleTheme(); }
      else if (e.code === "KeyN") { e.preventDefault(); showMenu(); }
      else if (e.code === "BracketLeft" || e.code === "BracketRight") {
        e.preventDefault();
        const names = Object.keys(S.layouts), i = names.indexOf(S.layout);
        const nxt = names[(i + (e.code === "BracketRight" ? 1 : -1) + names.length) % names.length];
        if (nxt) loadLayout(nxt);
      }
      return;
    }
    if (e.key === "Escape" && inField) { e.target.blur(); return; }
    if (!inField && !e.ctrlKey && !e.metaKey && !e.altKey && e.key.length === 1 && /[A-Za-z0-9^]/.test(e.key) && !$("#menu").open) {
      cmd.focus();  // start typing anywhere = command line (terminal style)
    }
  });

  function toggleTheme() {
    const r = document.documentElement;
    const next = r.dataset.theme === "light" ? "dark" : "light";
    r.dataset.theme = next;
    ls.set("theme", next);
  }

  /* ============================================================ live */
  let lastNews = 0, lastCrypto = 0;
  function refreshIds(ids) { S.panels.filter((p) => ids.includes(p.id)).forEach((p) => p.load(true)); }
  function connectEvents() {
    let es;
    try { es = new EventSource("/api/events"); } catch { return; }
    es.addEventListener("fill", (ev) => {
      const d = JSON.parse(ev.data);
      if (d.account === "paper") toast(`FILL ${d.side.toUpperCase()} ${d.qty} ${d.symbol} @ ${F.num(d.price)} (${d.status})`);
      refreshIds(d.account === "replay" ? ["replay"] : ["portfolio", "blotter", "fills", "balance", "journal", "journal_stats"]);
    });
    es.addEventListener("order", (ev) => { const d = JSON.parse(ev.data); refreshIds(d.account === "replay" ? [] : ["blotter", "portfolio"]); });
    es.addEventListener("portfolio", () => refreshIds(["portfolio", "blotter", "fills"]));
    es.addEventListener("account", () => refreshIds(["portfolio", "blotter", "fills", "balance", "journal", "journal_stats"]));
    es.addEventListener("alert", (ev) => { const d = JSON.parse(ev.data); toast(`${d.subject}\n${d.message}`, "alert", 12000); refreshIds(["alerts"]); });
    es.addEventListener("news", (ev) => {
      const d = JSON.parse(ev.data);
      if (d.headline) status(`NEWS ${(d.symbols || []).filter(Boolean).join(",")}: ${d.headline}`);
      if (Date.now() - lastNews > 60000) { lastNews = Date.now(); refreshIds(["news"]); }
    });
    es.addEventListener("insiders", () => refreshIds(["form4_feed", "clusters"]));
    es.addEventListener("crypto", () => { if (Date.now() - lastCrypto > 10000) { lastCrypto = Date.now(); refreshIds(["crypto"]); } });
  }

  async function tape() {
    try {
      const t = await api.get("/api/tape");
      $("#tapeInner").innerHTML = t.quotes.map((q) => `<span data-tkr="${F.esc(q.symbol)}"><b>${F.esc(q.symbol)}</b>${F.num(q.last)} <span class="${F.signClass(q.change_pct)}">${F.chg(q.change_pct)}</span></span>`).join("");
      $("#tapeInner").querySelectorAll("[data-tkr]").forEach((n) => n.addEventListener("click", () => setActive(n.dataset.tkr, true)));
      const m = $("#mkt");
      m.textContent = t.market; m.className = t.market;
      const f = t.feeds;
      $("#feeds").innerHTML = `FEEDS <b class="pos">${f.fresh}</b><b class="b-amber">${f.degraded + f.stale}</b><b class="neg">${f.error}</b>`;
    } catch { /* offline */ }
  }
  $("#feeds").addEventListener("click", () => runCommand("DQ"));
  function clocks() {
    const now = new Date();
    const fmt = (tz) => now.toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit", second: "2-digit" });
    $("#clkLocal").textContent = `${S.meta?.tz_label || "LOCAL"} ${now.toLocaleTimeString("en-GB")}`;
    $("#clkNY").textContent = `NY ${fmt("America/New_York")}`;
  }

  /* ============================================================ boot */
  async function boot() {
    const theme = ls.get("theme", "dark");
    if (theme === "light") document.documentElement.dataset.theme = "light";
    try { S.meta = await api.get("/api/meta"); }
    catch (err) { document.body.insertAdjacentHTML("beforeend", `<div class="txt error">Server not reachable: ${F.esc(err.message)}</div>`); return; }
    for (const p of S.meta.panels) {
      S.specs[p.id] = p;
      for (const c of p.commands) S.cmdIndex[c] = p.title;
    }
    Object.assign(S.cmdIndex, { BUY: "Paper buy order", SELL: "Paper sell order", CANCEL: "Cancel order", WATCH: "Watchlist add/del",
      LAYOUT: "Save/load layouts", RESET: "Reset paper account", CLOSE: "Close a position" });
    S.layouts = S.meta.layouts;
    S.history = ls.get("history", []);
    $("#provider").textContent = `prices: ${S.meta.provider}`;
    const notes = [];
    if (S.meta.demo) {
      notes.push("DEMO DATA - every company, price, person and number on screen is invented. Not real market data, not investment advice.");
      $("#cmd").placeholder = "NVRA  ·  NVRA GP  ·  HLCN REPORT  ·  BUY 10 NVRA  ·  HELP";
    } else if (S.meta.synthetic) notes.push("SYNTHETIC PRICES - not real market data. Set [market_data] provider = \"yahoo\" in config.toml.");
    if (!S.meta.sec_ok) notes.push("SEC EDGAR needs your contact e-mail: set [sec] user_agent in config.toml to enable insider, 13F/13D and filing panels.");
    if (notes.length) { $("#banner").textContent = notes.join("  ·  "); $("#banner").hidden = false; }
    S.active = ls.get("active", null);
    if (S.active) $("#activeTicker").textContent = S.active;
    const work = ls.get("work", null);
    const start = S.meta.last_layout && S.layouts[S.meta.last_layout] ? S.meta.last_layout : Object.keys(S.layouts)[0];
    if (work && work.panels && work.panels.length && work.panels.every((p) => S.specs[p.id])) loadLayout(work.layout || start, work);
    else loadLayout(start);
    renderTabs();
    connectEvents();
    tape(); setInterval(tape, 30000);
    clocks(); setInterval(clocks, 1000);
    status(`Ready - ${Object.keys(S.specs).length} panels. Type HELP or press / to start.`);
  }
  window.SN = { runCommand, openPanel, setActive, state: S };
  boot();
})();
