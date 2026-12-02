/* Generic view renderer: turns the JSON "blocks" returned by panels into DOM. */
(function () {
  const esc = F.esc;

  function title(t) { return t ? `<div class="btitle">${esc(t)}</div>` : ""; }

  function kv(b) {
    const cols = Math.max(1, b.cols || 2);
    const items = b.items.map((it) => {
      const [h, c] = F.cell(it.v, it.fmt || (typeof it.v === "number" ? "num" : "text"));
      return `<div class="it"><span class="k" title="${esc(it.k)}">${esc(it.k)}</span><span class="v ${c}">${h}</span></div>`;
    }).join("");
    return `${title(b.title)}<div class="kv" style="grid-template-columns:repeat(${cols},minmax(0,1fr))">${items}</div>`;
  }

  function tableEl(b, ctl) {
    const wrap = document.createElement("div");
    const hasActions = b.rows.some((r) => r._actions && r._actions.length);
    let sortKey = null, sortDir = 1;
    const draw = () => {
      let rows = b.rows.slice();
      if (sortKey) {
        rows.sort((a, c) => {
          const x = a[sortKey], y = c[sortKey];
          if (x === y) return 0;
          if (x === null || x === undefined) return 1;
          if (y === null || y === undefined) return -1;
          return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y))) * sortDir;
        });
      }
      const head = b.columns.map((c) => {
        const numeric = ["num", "int", "money", "big", "pct", "chg", "tone"].includes(c.fmt);
        return `<th data-k="${esc(c.key)}" class="${numeric ? "n" : ""} ${sortKey === c.key ? "sorted" : ""}">${esc(c.label)}${sortKey === c.key ? (sortDir > 0 ? " ▲" : " ▼") : ""}</th>`;
      }).join("") + (hasActions ? "<th></th>" : "");
      const body = rows.map((r, ri) => {
        const tds = b.columns.map((c) => {
          const [h, cls] = F.cell(r[c.key], c.fmt);
          const full = typeof r[c.key] === "string" && r[c.key].length > 40 ? ` title="${esc(r[c.key])}"` : "";
          return `<td class="${cls}"${full}>${h}</td>`;
        }).join("");
        const acts = hasActions ? `<td>${(r._actions || []).map((a, ai) => `<button class="rowact" data-r="${b.rows.indexOf(r)}" data-a="${ai}">${esc(a.label)}</button>`).join("")}</td>` : "";
        return `<tr data-i="${ri}">${tds}${acts}</tr>`;
      }).join("");
      wrap.innerHTML = `${title(b.title)}${rows.length ? `<table class="t"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>` : `<div class="empty">${esc(b.empty || "No rows.")}</div>`}` +
        (b.truncated ? `<div class="tmore">showing ${b.rows.length} of ${b.total}</div>` : "");
      wrap.querySelectorAll("th[data-k]").forEach((th) => th.addEventListener("click", () => {
        const k = th.dataset.k;
        sortDir = sortKey === k ? -sortDir : -1;
        sortKey = k;
        draw();
      }));
      wrap.querySelectorAll("button.rowact").forEach((btn) => btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const a = b.rows[+btn.dataset.r]._actions[+btn.dataset.a];
        if (a.confirm && !window.confirm(a.confirm)) return;
        ctl.action(a.action, a.payload || {});
      }));
    };
    draw();
    return wrap;
  }

  function chartEl(b, ctl) {
    const wrap = document.createElement("div");
    wrap.className = "chart";
    wrap.innerHTML = title(b.title);
    const holder = document.createElement("div");
    wrap.appendChild(holder);
    const draw = () => {
      try {
        if (b.kind === "candle") Charts.candle(holder, b);
        else if (b.kind === "bar") Charts.bar(holder, b);
        else Charts.line(holder, b);
      } catch (err) { holder.innerHTML = `<div class="txt error">chart error: ${esc(err.message)}</div>`; console.error(err); }
    };
    requestAnimationFrame(draw);
    let lastW = 0, t = null;
    new ResizeObserver(() => {
      const w = holder.clientWidth;
      if (Math.abs(w - lastW) < 8) return;
      lastW = w; clearTimeout(t); t = setTimeout(draw, 120);
    }).observe(holder);
    return wrap;
  }

  function heatColor(v, scale) {
    if (v === null || v === undefined) return "#2a313d";
    const x = Math.max(-1, Math.min(1, v / (scale || 0.03)));
    const a = 0.25 + Math.abs(x) * 0.7;
    return x >= 0 ? `rgba(30,170,90,${a})` : `rgba(220,60,60,${a})`;
  }
  function heatmap(b) {
    const cells = b.cells.map((c) => `<div class="c" style="background:${heatColor(c.value, b.scale)}" ${c.ticker ? `data-tkr="${esc(c.ticker)}"` : ""} title="${esc(c.label)}">
      <span class="l">${esc(c.label)}</span><span class="s">${esc(c.sub || "")}</span><span class="v">${F.text(c.value, b.fmt || "chg")}</span></div>`).join("");
    return `${title(b.title)}<div class="heat">${cells}</div>`;
  }
  function matrix(b) {
    const head = `<tr><th></th>${b.cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>`;
    const rows = b.rows.map((r, i) => `<tr><th>${esc(r)}</th>${b.values[i].map((v) => {
      const bg = v === null ? "#1d222b" : v >= 0 ? `rgba(30,170,90,${0.15 + 0.75 * Math.min(1, v)})` : `rgba(220,60,60,${0.15 + 0.75 * Math.min(1, -v)})`;
      return `<td style="background:${bg}">${v === null ? "" : v.toFixed(2)}</td>`;
    }).join("")}</tr>`).join("");
    return `${title(b.title)}<div style="overflow:auto"><table class="mx">${head}${rows}</table></div>`;
  }

  function formEl(b, ctl) {
    const f = document.createElement("form");
    f.className = "f" + (b.inline ? " inline" : "");
    f.innerHTML = (b.title ? `<div class="btitle" style="grid-column:1/-1">${esc(b.title)}</div>` : "") + b.fields.map((fd) => {
      const v = fd.value ?? "";
      const lab = esc(fd.label || fd.name);
      if (fd.type === "hidden") return `<input type="hidden" name="${esc(fd.name)}" value="${esc(v)}">`;
      if (fd.type === "select") {
        const opts = (fd.options || []).map((o) => {
          const val = typeof o === "object" ? o.value : o, lb = typeof o === "object" ? o.label : o === "" ? "—" : o;
          return `<option value="${esc(val)}" ${String(val) === String(v) ? "selected" : ""}>${esc(lb)}</option>`;
        }).join("");
        return `<label>${lab}<select name="${esc(fd.name)}">${opts}</select></label>`;
      }
      if (fd.type === "textarea") return `<label class="wide">${lab}<textarea name="${esc(fd.name)}" placeholder="${esc(fd.placeholder || "")}">${esc(v)}</textarea></label>`;
      if (fd.type === "checkbox") return `<label class="cb"><input type="checkbox" name="${esc(fd.name)}" ${v ? "checked" : ""}>${lab}</label>`;
      return `<label>${lab}<input type="${fd.type === "number" ? "number" : fd.type === "date" ? "date" : "text"}" name="${esc(fd.name)}" value="${esc(v)}" placeholder="${esc(fd.placeholder || "")}" ${fd.step ? `step="${esc(fd.step)}"` : fd.type === "number" ? 'step="any"' : ""}></label>`;
    }).join("") + `<button type="submit">${esc(b.submit || "Submit")}</button>`;
    f.addEventListener("submit", (e) => {
      e.preventDefault();
      const data = { ...(b.extra || {}) };
      for (const fd of b.fields) {
        const inp = f.elements[fd.name];
        if (!inp) continue;
        data[fd.name] = fd.type === "checkbox" ? (inp.checked ? "1" : "") : inp.value;
      }
      if (b.action === "set_params") ctl.setParams(data);
      else ctl.action(b.action, data);
    });
    f.addEventListener("keydown", (e) => { if (e.key === "Enter" && e.ctrlKey) f.requestSubmit(); e.stopPropagation(); });
    return f;
  }

  function buttonsEl(b, ctl) {
    const wrap = document.createElement("div");
    wrap.innerHTML = title(b.title) + '<div class="btns"></div>';
    const box = wrap.querySelector(".btns");
    for (const it of b.items) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = it.label;
      btn.addEventListener("click", () => {
        if (it.confirm && !window.confirm(it.confirm)) return;
        if (it.autoplay) return ctl.autoplay(btn, it);
        if (it.action) ctl.action(it.action, it.payload || {});
        else if (it.command) ctl.command(it.command);
        else if (it.params) ctl.setParams(it.params);
      });
      if (ctl.isPlaying && ctl.isPlaying(it)) btn.classList.add("playing");
      box.appendChild(btn);
    }
    return wrap;
  }

  function block(b, ctl) {
    if (!b) return null;
    let node;
    switch (b.type) {
      case "kv": node = document.createElement("div"); node.innerHTML = kv(b); break;
      case "table": node = tableEl(b, ctl); break;
      case "chart": node = chartEl(b, ctl); break;
      case "heatmap": node = document.createElement("div"); node.innerHTML = heatmap(b); break;
      case "matrix": node = document.createElement("div"); node.innerHTML = matrix(b); break;
      case "graph": node = document.createElement("div"); node.className = "chart"; node.innerHTML = title(b.title);
        { const h = document.createElement("div"); node.appendChild(h); requestAnimationFrame(() => Charts.graph(h, b, (t) => ctl.ticker(t))); } break;
      case "text": node = document.createElement("div");
        node.innerHTML = title(b.title) + (b.markdown ? `<div class="md">${F.md(b.text || "")}</div>` : `<div class="txt ${esc(b.cls || "")}">${esc(b.text || "")}</div>`); break;
      case "form": node = formEl(b, ctl); break;
      case "buttons": node = buttonsEl(b, ctl); break;
      case "link": node = document.createElement("div"); node.innerHTML = `<a href="${esc(b.url)}" target="_blank" rel="noopener">${esc(b.label)} ↗</a>`; break;
      case "html": node = document.createElement("div"); node.innerHTML = title(b.title) + b.html; break;
      case "row": node = document.createElement("div"); node.className = "row";
        for (const c of b.blocks || []) { const n = block(c, ctl); if (n) node.appendChild(n); } break;
      default: node = document.createElement("div"); node.innerHTML = `<div class="txt muted">[unknown block ${esc(b.type)}]</div>`;
    }
    if (b.type !== "row") node.classList.add("blk");
    else node.classList.add("blk");
    return node;
  }

  function view(body, v, ctl) {
    body.innerHTML = "";
    for (const b of v.blocks || []) {
      const n = block(b, ctl);
      if (n) body.appendChild(n);
    }
    body.querySelectorAll("[data-tkr]").forEach((n) => n.addEventListener("click", (e) => { e.stopPropagation(); ctl.ticker(n.dataset.tkr); }));
  }

  window.Render = { view, block };
})();
