/* Formatting helpers shared by renderers. */
(function () {
  const F = {};
  F.esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNum = (v) => typeof v === "number" && isFinite(v);

  F.compact = (v) => {
    if (!isNum(v)) return "–";
    const a = Math.abs(v);
    const units = [[1e12, "T"], [1e9, "B"], [1e6, "M"], [1e3, "K"]];
    for (const [d, s] of units) if (a >= d) return (v / d).toFixed(a / d >= 100 ? 1 : 2) + s;
    return v.toFixed(a < 10 && a % 1 ? 2 : 0);
  };
  F.num = (v, dp) => {
    if (!isNum(v)) return "–";
    const a = Math.abs(v);
    const d = dp ?? (a >= 1000 ? 2 : a >= 1 ? 2 : a === 0 ? 2 : 4);
    return v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  };
  F.pct = (v, dp = 2) => (isNum(v) ? (v * 100).toFixed(dp) + "%" : "–");
  F.chg = (v) => (isNum(v) ? (v > 0 ? "+" : "") + (v * 100).toFixed(2) + "%" : "–");
  F.money = (v) => {
    if (!isNum(v)) return "–";
    const a = Math.abs(v);
    if (a >= 1e9) return (v < 0 ? "-$" : "$") + F.compact(a);
    return (v < 0 ? "-$" : "$") + a.toLocaleString("en-US", { maximumFractionDigits: a >= 1000 ? 0 : 2, minimumFractionDigits: a >= 1000 ? 0 : 2 });
  };
  F.date = (v) => (v ? String(v).slice(0, 10) : "–");
  F.datetime = (v) => {
    if (!v) return "–";
    const d = new Date(v);
    if (isNaN(d)) return String(v);
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
  };
  F.signClass = (v) => (isNum(v) ? (v > 0 ? "pos" : v < 0 ? "neg" : "neu") : "");

  const STATUS = {
    filled: "b-green", partial: "b-cyan", pending: "b-amber", cancelled: "b-grey", rejected: "b-red", expired: "b-grey",
    new: "b-green", added: "b-green", "sold out": "b-red", reduced: "b-red", fresh: "b-green", degraded: "b-amber",
    stale: "b-amber", error: "b-red", up: "b-green", down: "b-red", upgrade: "b-green", downgrade: "b-red",
    init: "b-cyan", main: "b-grey", reit: "b-grey",
  };

  /** Return [html, cssClass] for a value in a given format. */
  F.cell = (v, fmt) => {
    switch (fmt) {
      case "num": return [F.num(v), "n"];
      case "int": return [isNum(v) ? Math.round(v).toLocaleString("en-US") : "–", "n"];
      case "money": return [F.money(v), "n " + (v < 0 ? "neg" : "")];
      case "big": return [F.compact(v), "n"];
      case "pct": return [F.pct(v), "n"];
      case "chg": return [F.chg(v), "n " + F.signClass(v)];
      case "tone": return [isNum(v) ? (v > 0 ? "+" : "") + v.toFixed(2) : "–", "n " + F.signClass(v)];
      case "date": return [F.esc(F.date(v)), ""];
      case "datetime": return [F.esc(F.datetime(v)), ""];
      case "ticker": return v ? [`<span class="tkr" data-tkr="${F.esc(v)}">${F.esc(v)}</span>`, ""] : ["–", ""];
      case "link": return v ? [`<a href="${F.esc(v)}" target="_blank" rel="noopener">open ↗</a>`, ""] : ["", ""];
      case "bool": return [v === true || v === 1 ? "✓" : v === false || v === 0 ? "—" : "", ""];
      case "side": {
        const s = String(v ?? "").toUpperCase();
        const c = ["BUY", "P", "CALL"].includes(s) ? "pos" : ["SELL", "S", "PUT"].includes(s) ? "neg" : "";
        return [F.esc(s), c];
      }
      case "status": {
        const k = String(v ?? "").toLowerCase();
        return v ? [`<span class="badge ${STATUS[k] || "b-grey"}">${F.esc(v)}</span>`, ""] : ["", ""];
      }
      default:
        if (isNum(v)) return [F.num(v), "n"];
        return [F.esc(v ?? ""), String(v ?? "").length > 60 ? "wrap" : ""];
    }
  };
  F.text = (v, fmt) => {
    const [h] = F.cell(v, fmt);
    const d = document.createElement("div");
    d.innerHTML = h;
    return d.textContent;
  };

  /** Very small markdown subset for AI answers: headings, bold, bullets, code. */
  F.md = (src) => {
    const lines = F.esc(src).split("\n");
    let out = "", inList = false;
    for (let ln of lines) {
      ln = ln.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>");
      const h = ln.match(/^(#{1,3})\s+(.*)/);
      const li = ln.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)/);
      if (li) { if (!inList) { out += "<ul>"; inList = true; } out += `<li>${li[1]}</li>`; continue; }
      if (inList) { out += "</ul>"; inList = false; }
      if (h) out += `<h${h[1].length + 1}>${h[2]}</h${h[1].length + 1}>`;
      else if (ln.trim()) out += `<p>${ln}</p>`;
    }
    if (inList) out += "</ul>";
    return out;
  };
  window.F = F;
})();
