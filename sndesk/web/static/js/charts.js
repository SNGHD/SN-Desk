/* Dependency-free SVG charts: line (time or category axis), bar, candlestick, network graph. */
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const PALETTE = ["#ff9e1b", "#4cc9f0", "#2ecc71", "#e056fd", "#f9e154", "#ff5f56", "#5b8cff", "#a0a8b4", "#1abc9c", "#fd79a8"];
  const tip = () => document.getElementById("tooltip");

  function el(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    if (parent) parent.appendChild(e);
    return e;
  }
  function niceTicks(min, max, n = 5) {
    if (!isFinite(min) || !isFinite(max)) return [];
    if (min === max) { min -= 1; max += 1; }
    const span = max - min, step0 = span / n, mag = Math.pow(10, Math.floor(Math.log10(step0)));
    const step = [1, 2, 2.5, 5, 10].map((x) => x * mag).find((x) => span / x <= n) || mag * 10;
    const out = [];
    for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) out.push(+v.toFixed(10));
    return out;
  }
  function yfmt(v, f) {
    if (f === "pct") return (v * 100).toFixed(Math.abs(v) < 0.1 ? 1 : 0) + "%";
    if (f === "money") return "$" + F.compact(v);
    if (Math.abs(v) >= 10000) return F.compact(v);
    return Math.abs(v) < 10 ? v.toFixed(2) : v.toFixed(Math.abs(v) < 1000 ? 1 : 0);
  }
  function tfmt(t, spanMs) {
    const d = new Date(t), p = (n) => String(n).padStart(2, "0");
    if (spanMs < 3 * 86400e3) return `${p(d.getHours())}:${p(d.getMinutes())}`;
    if (spanMs < 400 * 86400e3) return `${d.toLocaleString("en-US", { month: "short" })} ${p(d.getDate())}`;
    return `${d.toLocaleString("en-US", { month: "short" })} ${String(d.getFullYear()).slice(2)}`;
  }
  function showTip(evt, text) {
    const t = tip();
    t.textContent = text;
    t.hidden = false;
    const x = Math.min(evt.clientX + 14, window.innerWidth - t.offsetWidth - 8);
    t.style.left = x + "px";
    t.style.top = Math.max(4, evt.clientY - t.offsetHeight - 10) + "px";
  }
  const hideTip = () => { tip().hidden = true; };
  function legend(container, names) {
    if (names.length < 2) return;
    const lg = document.createElement("div");
    lg.className = "legend";
    lg.innerHTML = names.map((n, i) => `<span><i style="background:${PALETTE[i % PALETTE.length]}"></i>${F.esc(n)}</span>`).join("");
    container.appendChild(lg);
  }
  function frame(container, H) {
    container.innerHTML = "";
    const W = Math.max(260, container.clientWidth || 600);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H });
    container.appendChild(svg);
    return { svg, W, H };
  }
  function yAxis(svg, ticks, y, W, m, f) {
    const g = el("g", { class: "grid" }, svg), a = el("g", { class: "axis" }, svg);
    for (const v of ticks) {
      el("line", { x1: m.l, x2: W - m.r, y1: y(v), y2: y(v) }, g);
      const t = el("text", { x: W - m.r + 4, y: y(v) + 3 }, a);
      t.textContent = yfmt(v, f);
    }
  }

  /* ---------------------------------------------------------------- line */
  function line(container, b) {
    const series = (b.series || []).filter((s) => s.data && s.data.length);
    if (!series.length) { container.innerHTML = '<div class="empty">No data</div>'; return; }
    const cat = b.kind === "category";
    const H = b.height || 220, m = { l: 6, r: 56, t: 8, b: 18 };
    const { svg, W } = frame(container, H);
    let labels = [];
    if (cat) {
      const seen = new Set();
      series.forEach((s) => s.data.forEach(([k]) => { if (!seen.has(k)) { seen.add(k); labels.push(k); } }));
    }
    const pts = series.map((s) => s.data.map(([x, v]) => [cat ? labels.indexOf(x) : Date.parse(x), v]).filter((p) => p[1] !== null && isFinite(p[0])));
    const allX = pts.flat().map((p) => p[0]), allY = pts.flat().map((p) => p[1]);
    if (!allY.length) { container.innerHTML = '<div class="empty">No data</div>'; return; }
    let x0 = Math.min(...allX), x1 = Math.max(...allX);
    if (x0 === x1) { x0 -= 1; x1 += 1; }
    let y0 = Math.min(...allY), y1 = Math.max(...allY);
    if (b.zero_line || b.area) { y0 = Math.min(y0, 0); y1 = Math.max(y1, 0); }
    const pad = (y1 - y0) * 0.06 || 1; y0 -= pad; y1 += pad;
    const x = (v) => m.l + ((v - x0) / (x1 - x0)) * (W - m.l - m.r);
    const y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
    yAxis(svg, niceTicks(y0, y1, 5), y, W, m, b.y_fmt);
    const ax = el("g", { class: "axis" }, svg);
    if (cat) {
      labels.forEach((l, i) => { const t = el("text", { x: x(i), y: H - 4, "text-anchor": "middle" }, ax); t.textContent = l; });
    } else {
      const n = Math.max(2, Math.floor((W - 80) / 90));
      for (let i = 0; i <= n; i++) {
        const tv = x0 + ((x1 - x0) * i) / n, t = el("text", { x: x(tv), y: H - 4, "text-anchor": i === 0 ? "start" : i === n ? "end" : "middle" }, ax);
        t.textContent = tfmt(tv, x1 - x0);
      }
    }
    if (b.zero_line && y0 < 0 && y1 > 0) el("line", { x1: m.l, x2: W - m.r, y1: y(0), y2: y(0), stroke: "#5b6370", "stroke-dasharray": "3 3" }, svg);
    pts.forEach((p, i) => {
      if (!p.length) return;
      const c = PALETTE[i % PALETTE.length];
      const d = p.map((q, j) => `${j ? "L" : "M"}${x(q[0]).toFixed(1)},${y(q[1]).toFixed(1)}`).join("");
      if (b.area && i === 0) el("path", { d: `${d}L${x(p[p.length - 1][0])},${y(Math.max(y0, 0))}L${x(p[0][0])},${y(Math.max(y0, 0))}Z`, fill: c, opacity: 0.12 }, svg);
      el("path", { d, fill: "none", stroke: c, "stroke-width": cat ? 1.8 : 1.4 }, svg);
      if (cat) p.forEach((q) => el("circle", { cx: x(q[0]), cy: y(q[1]), r: 2.4, fill: c }, svg));
    });
    // hover
    const vline = el("line", { y1: m.t, y2: H - m.b, stroke: "#ff9e1b", "stroke-width": 0.6, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (evt) => {
      const r = svg.getBoundingClientRect(), px = ((evt.clientX - r.left) / r.width) * W;
      const xv = x0 + ((px - m.l) / (W - m.l - m.r)) * (x1 - x0);
      const lines = [];
      let snap = null;
      pts.forEach((p, i) => {
        if (!p.length) return;
        let best = p[0];
        for (const q of p) if (Math.abs(q[0] - xv) < Math.abs(best[0] - xv)) best = q;
        snap = snap ?? best[0];
        lines.push(`${series[i].name}: ${b.y_fmt === "pct" ? F.pct(best[1]) : b.y_fmt === "money" ? F.money(best[1]) : F.num(best[1])}`);
      });
      vline.setAttribute("x1", x(snap)); vline.setAttribute("x2", x(snap)); vline.setAttribute("visibility", "visible");
      showTip(evt, `${cat ? labels[snap] : F.datetime(new Date(snap).toISOString())}\n${lines.join("\n")}`);
    });
    hit.addEventListener("mouseleave", () => { vline.setAttribute("visibility", "hidden"); hideTip(); });
    legend(container, series.map((s) => s.name));
  }

  /* ----------------------------------------------------------------- bar */
  function bar(container, b) {
    const labels = b.labels || [], vals = (b.values || []).map((v) => (v === null ? 0 : v));
    if (!labels.length) { container.innerHTML = '<div class="empty">No data</div>'; return; }
    const rot = labels.length > 8;
    const H = b.height || 200, m = { l: 6, r: 56, t: 8, b: rot ? 52 : 18 };
    const { svg, W } = frame(container, H);
    let y0 = Math.min(0, ...vals), y1 = Math.max(0, ...vals);
    if (y0 === y1) y1 = y0 + 1;
    const pad = (y1 - y0) * 0.08; y1 += pad; if (y0 < 0) y0 -= pad;
    const y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b);
    yAxis(svg, niceTicks(y0, y1, 4), y, W, m, b.y_fmt);
    const bw = (W - m.l - m.r) / labels.length;
    const ax = el("g", { class: "axis" }, svg);
    labels.forEach((l, i) => {
      const v = vals[i], c = b.colors === "neutral" ? "#ff9e1b" : v >= 0 ? "#2ecc71" : "#ff5f56";
      const r = el("rect", { x: m.l + i * bw + bw * 0.15, width: bw * 0.7, y: Math.min(y(v), y(0)), height: Math.max(1, Math.abs(y(v) - y(0))), fill: c, opacity: 0.85 }, svg);
      r.addEventListener("mousemove", (e) => showTip(e, `${l}\n${b.y_fmt === "pct" ? F.pct(v) : b.y_fmt === "money" ? F.money(v) : F.num(v)}`));
      r.addEventListener("mouseleave", hideTip);
      const cx = m.l + i * bw + bw / 2;
      const t = el("text", rot ? { x: cx, y: H - m.b + 10, transform: `rotate(-40 ${cx} ${H - m.b + 10})`, "text-anchor": "end" } : { x: cx, y: H - 4, "text-anchor": "middle" }, ax);
      t.textContent = String(l).length > 22 ? String(l).slice(0, 21) + "…" : l;
    });
  }

  /* -------------------------------------------------------------- candle */
  function candle(container, b) {
    const d = b.data || [];
    if (!d.length) { container.innerHTML = '<div class="empty">No data</div>'; return; }
    const H = b.height || 300, m = { l: 6, r: 58, t: 8, b: 18 };
    const { svg, W } = frame(container, H);
    const volH = b.volume ? (H - m.t - m.b) * 0.18 : 0;
    const times = d.map((r) => Date.parse(r[0]));
    const ov = (b.overlays || []).map((o) => { const mp = new Map(o.data.map(([t, v]) => [Date.parse(t), v])); return times.map((t) => mp.get(t) ?? null); });
    const lows = d.map((r) => r[3]).concat(ov.flat().filter((v) => v !== null)), highs = d.map((r) => r[2]).concat(ov.flat().filter((v) => v !== null));
    let y0 = Math.min(...lows), y1 = Math.max(...highs);
    const pad = (y1 - y0) * 0.05 || 1; y0 -= pad; y1 += pad;
    const n = d.length, pw = W - m.l - m.r, step = pw / n;
    const x = (i) => m.l + step * (i + 0.5);
    const y = (v) => m.t + (1 - (v - y0) / (y1 - y0)) * (H - m.t - m.b - volH);
    yAxis(svg, niceTicks(y0, y1, 5), y, W, m, "num");
    const vmax = Math.max(...d.map((r) => r[5] || 0)) || 1;
    const g = el("g", {}, svg);
    const bwid = Math.min(14, Math.max(1, step * 0.66));
    d.forEach((r, i) => {
      const [, o, h, l, c, v] = r, up = c >= o, col = up ? "#2ecc71" : "#ff5f56";
      if (b.volume) el("rect", { x: x(i) - bwid / 2, width: bwid, y: H - m.b - (v / vmax) * volH, height: (v / vmax) * volH, fill: col, opacity: 0.25 }, g);
      if (n > 260) return; // too dense for bodies -> close line below
      el("line", { x1: x(i), x2: x(i), y1: y(h), y2: y(l), stroke: col, "stroke-width": 1 }, g);
      el("rect", { x: x(i) - bwid / 2, width: bwid, y: y(Math.max(o, c)), height: Math.max(1, Math.abs(y(o) - y(c))), fill: up ? "#0b0d10" : col, stroke: col }, g);
    });
    if (n > 260) el("path", { d: d.map((r, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(r[4]).toFixed(1)}`).join(""), fill: "none", stroke: "#ff9e1b", "stroke-width": 1.3 }, svg);
    const ovColors = ["#4cc9f0", "#f9e154", "#e056fd", "#a0a8b4"];
    ov.forEach((vals, k) => {
      let dstr = "", pen = false;
      vals.forEach((v, i) => { if (v === null) { pen = false; return; } dstr += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
      if (dstr) el("path", { d: dstr, fill: "none", stroke: ovColors[k % 4], "stroke-width": 1.1, opacity: 0.9 }, svg);
    });
    for (const mk of b.markers || []) {
      const t = Date.parse(mk.t);
      let i = times.findIndex((tt, j) => tt <= t && (j === n - 1 || times[j + 1] > t));
      if (i < 0) i = n - 1;
      const buy = mk.side === "buy", yy = y(mk.price), xx = x(i);
      el("path", { d: buy ? `M${xx},${yy + 4}l-5,9h10z` : `M${xx},${yy - 4}l-5,-9h10z`, fill: buy ? "#2ecc71" : "#ff5f56", stroke: "#000" }, svg);
    }
    const ax = el("g", { class: "axis" }, svg), span = times[n - 1] - times[0];
    const k = Math.max(1, Math.min(n - 1, Math.floor(pw / 95)));
    for (let j = 0; j <= k; j++) {
      const i = Math.min(n - 1, Math.round(((n - 1) * j) / k)), t = el("text", { x: x(i), y: H - 4, "text-anchor": j === 0 ? "start" : j === k ? "end" : "middle" }, ax);
      t.textContent = tfmt(times[i], span);
    }
    const last = d[n - 1][4], ly = y(last);
    el("rect", { x: W - m.r + 1, y: ly - 7, width: m.r - 2, height: 14, fill: "#ff9e1b" }, svg);
    const lt = el("text", { x: W - m.r + 4, y: ly + 4, fill: "#000", "font-size": 10, "font-family": "monospace" }, svg);
    lt.textContent = yfmt(last, "num");
    const vline = el("line", { y1: m.t, y2: H - m.b, stroke: "#ff9e1b", "stroke-width": 0.6, visibility: "hidden" }, svg);
    const hit = el("rect", { x: m.l, y: m.t, width: pw, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (evt) => {
      const r = svg.getBoundingClientRect(), px = ((evt.clientX - r.left) / r.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.floor((px - m.l) / step)));
      const [t, o, h, l, c, v] = d[i];
      vline.setAttribute("x1", x(i)); vline.setAttribute("x2", x(i)); vline.setAttribute("visibility", "visible");
      const extra = (b.overlays || []).map((o2, kk) => (ov[kk][i] !== null ? `\n${o2.name} ${F.num(ov[kk][i])}` : "")).join("");
      showTip(evt, `${F.datetime(t)}\nO ${F.num(o)}  H ${F.num(h)}\nL ${F.num(l)}  C ${F.num(c)}\nVol ${F.compact(v)}${extra}`);
    });
    hit.addEventListener("mouseleave", () => { vline.setAttribute("visibility", "hidden"); hideTip(); });
    legend(container, (b.overlays || []).length ? ["Price", ...(b.overlays || []).map((o) => o.name)] : []);
  }

  /* --------------------------------------------------------------- graph */
  function graph(container, b, onTicker) {
    const nodes = b.nodes || [];
    if (nodes.length < 2) { container.innerHTML = '<div class="empty">No relationships yet.</div>'; return; }
    const H = Math.max(260, Math.min(520, 120 + nodes.length * 14));
    const { svg, W } = frame(container, H);
    const cx = W / 2, cy = H / 2, R = Math.min(W, H) / 2 - 40;
    const colors = { self: "#ff9e1b", peer: "#4cc9f0", supplier: "#2ecc71", customer: "#e056fd", partner: "#f9e154", competitor: "#ff5f56" };
    const pos = {};
    const others = nodes.filter((nd) => nd.id !== b.center);
    pos[b.center] = [cx, cy];
    others.forEach((nd, i) => { const a = (2 * Math.PI * i) / others.length - Math.PI / 2; pos[nd.id] = [cx + R * Math.cos(a), cy + R * Math.sin(a)]; });
    for (const e of b.edges || []) {
      const p = pos[e.source], q = pos[e.target];
      if (!p || !q) continue;
      const nd = nodes.find((x2) => x2.id === e.target);
      el("line", { x1: p[0], y1: p[1], x2: q[0], y2: q[1], stroke: colors[nd?.group] || "#5b6370", "stroke-width": 1, opacity: 0.6 }, svg);
    }
    for (const nd of nodes) {
      const [x1, y1] = pos[nd.id];
      const g = el("g", { style: "cursor:pointer" }, svg);
      el("circle", { cx: x1, cy: y1, r: nd.id === b.center ? 22 : 15, fill: "#0b0d10", stroke: colors[nd.group] || "#a0a8b4", "stroke-width": 2 }, g);
      const t = el("text", { x: x1, y: y1 + 3.5, "text-anchor": "middle", fill: "#d7dbe0", "font-size": nd.id === b.center ? 11 : 9.5, "font-family": "monospace" }, g);
      t.textContent = String(nd.label).slice(0, 9);
      g.addEventListener("click", () => onTicker && /^[A-Z0-9.\-]{1,8}$/.test(nd.id) && onTicker(nd.id));
      g.addEventListener("mousemove", (e) => showTip(e, `${nd.label}\n${nd.group}`));
      g.addEventListener("mouseleave", hideTip);
    }
    const lg = document.createElement("div");
    lg.className = "legend";
    lg.innerHTML = Object.entries(colors).map(([k, c]) => `<span><i style="background:${c}"></i>${k}</span>`).join("");
    container.appendChild(lg);
  }

  window.Charts = { line, bar, candle, graph, PALETTE };
})();
