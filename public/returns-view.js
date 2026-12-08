/* ETF Returns view: every Trading 212 ETF ranked by trailing GBP total return.
   Data: data/etf_returns.json, written weekly by scripts/fetch_etf_returns.py (justETF, dividends reinvested). */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const PERIODS = [["r1", "1Y", 1], ["r2", "2Y", 2], ["r3", "3Y", 3], ["r5", "5Y", 5], ["r10", "10Y", 10], ["r15", "15Y", 15]];
  const SECTOR_COLORS = {
    "Broad market": "#2962ff", "Factor / style": "#7c3aed", "Sector": "#f59e0b", "Technology": "#38bdf8",
    "Thematic": "#22c55e", "Property": "#b45309", "Infrastructure": "#64748b", "Commodity": "#eab308",
    "Bonds and debt": "#94a3b8", "Multi-asset": "#ec4899", "Crypto": "#f97316",
    "Leveraged / inverse": "#f23645", "Cash / money market": "#707070",
  };
  const OFF_BY_DEFAULT = ["Leveraged / inverse", "Cash / money market"];
  const PAGE = 200;
  const COLS = [
    { key: "rank", label: "#", num: true, sort: false },
    { key: "ticker", label: "Ticker" },
    { key: "name", label: "Fund" },
    { key: "sector", label: "Type" },
    ...PERIODS.map(([k, l]) => ({ key: k, label: l, num: true, pct: true, title: `Annualised GBP total return over ${l}` })),
    { key: "rmax", label: "Since start", num: true, pct: true, title: "Annualised return since the first justETF price" },
    { key: "mdd", label: "Worst fall", num: true, pct: true, title: "Largest peak-to-trough fall since the first justETF price" },
    { key: "since", label: "Data from" },
  ];

  const state = {
    data: null, rows: [], period: "r5", sort: "r5", dir: -1, sectors: null,
    q: "", dedupe: true, limit: PAGE, loading: null, wired: false,
  };

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (v) => (v == null ? "&middot;" : v.toFixed(1));
  const tone = (v) => (v == null ? "rt-na" : v > 0 ? "rt-pos" : v < 0 ? "rt-neg" : "");
  const periodLabel = (k) => (PERIODS.find((p) => p[0] === k) || [k, k])[1];
  const periodYears = (k) => (PERIODS.find((p) => p[0] === k) || [k, k, 0])[2];

  function niceDate(iso) {
    const d = new Date(iso + "T00:00:00Z");
    return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  }

  /* Share classes of one fund (Acc and Dist) carry the same name apart from the class tag.
     Hedged classes keep their own line, because the currency hedge changes the GBP return. */
  function fundKey(name) {
    return name.toLowerCase()
      .replace(/\((acc|dist|inc|dis|accumulating|distributing)\)/g, " ")
      .replace(/\b(acc|dist|inc|accumulating|distributing)\b/g, " ")
      .replace(/[^a-z0-9]+/g, " ").trim();
  }

  function prepare(doc) {
    const idx = Object.fromEntries(doc.cols.map((c, i) => [c, i]));
    const rows = doc.rows.map((a) => {
      const r = {};
      for (const c of doc.cols) r[c] = a[idx[c]];
      r.key = fundKey(r.name);
      return r;
    });
    const best = {};
    for (const r of rows) {
      const b = best[r.key];
      const gbp = (x) => (x.ccy === "GBP" || x.ccy === "GBX" ? 0 : 1);
      if (!b || r.since < b.since || (r.since === b.since && gbp(r) < gbp(b))) best[r.key] = r;
    }
    for (const r of rows) r.primary = best[r.key] === r;
    return rows;
  }

  function load() {
    if (!state.loading) {
      state.loading = fetch(`./data/etf_returns.json?t=${Date.now()}`, { cache: "no-store" })
        .then((res) => { if (!res.ok) throw new Error(`HTTP ${res.status}`); return res.json(); })
        .then((doc) => {
          state.data = doc;
          state.rows = prepare(doc);
          const all = [...new Set(state.rows.map((r) => r.sector))];
          state.sectors = new Set(all.filter((s) => OFF_BY_DEFAULT.indexOf(s) < 0));
        });
    }
    return state.loading;
  }

  function matches(r, q) {
    return !q || r.ticker.toLowerCase().includes(q) || r.name.toLowerCase().includes(q) || r.isin.toLowerCase() === q;
  }

  function visible() {
    const q = state.q.trim().toLowerCase();
    return state.rows.filter((r) => state.sectors.has(r.sector) && (!state.dedupe || r.primary) && matches(r, q));
  }

  function sorted(rows, key, dir) {
    return rows.slice().sort((a, b) => {
      const x = a[key], y = b[key];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      if (typeof x === "string") return x.localeCompare(y) * dir;
      return (x - y) * dir;
    });
  }

  function renderChips() {
    const q = state.q.trim().toLowerCase();
    const counts = {};
    for (const r of state.rows) {
      if ((state.dedupe && !r.primary) || !matches(r, q)) continue;
      counts[r.sector] = (counts[r.sector] || 0) + 1;
    }
    const order = Object.keys(SECTOR_COLORS).filter((s) => counts[s] != null)
      .concat(Object.keys(counts).filter((s) => !SECTOR_COLORS[s]));
    $("retChips").innerHTML = order.map((s) => `<button class="gv-chip" data-ret-sector="${esc(s)}" aria-pressed="${state.sectors.has(s)}">
        <span class="gv-chip-dot" style="background:${SECTOR_COLORS[s] || "#8c8c8c"}"></span>${esc(s)} &middot; ${counts[s]}</button>`).join("")
      + `<button class="gv-chip" data-ret-preset="equity">Equity only</button><button class="gv-chip" data-ret-preset="reset">Reset</button>`;
  }

  function renderBars(rows) {
    const k = state.period;
    const top = sorted(rows.filter((r) => r[k] != null), k, -1).slice(0, 20);
    const n = rows.filter((r) => r[k] != null).length;
    $("retBarsHead").innerHTML = `<div class="rt-card-title">Top 20 by ${periodYears(k)}-year return</div>
      <div class="rt-card-sub">% a year, GBP, dividends reinvested, to ${esc(niceDate(state.data.asof))} &middot; ${n} funds in the filter have ${periodYears(k)} years of prices</div>`;
    if (!top.length) {
      $("retBars").innerHTML = `<div class="rt-empty">No fund in the filter has ${periodYears(k)} years of prices.</div>`;
      return;
    }
    const maxAbs = Math.max(...top.map((r) => Math.abs(r[k]))) || 1;
    $("retBars").innerHTML = top.map((r, i) => {
      const w = Math.max(1.5, (Math.abs(r[k]) / maxAbs) * 100);
      const col = r[k] < 0 ? "var(--tv-red)" : SECTOR_COLORS[r.sector] || "var(--tv-blue)";
      return `<a class="rt-bar-row" href="https://www.justetf.com/uk/etf-profile.html?isin=${esc(r.isin)}" target="_blank" rel="noopener" title="${esc(r.name)} (${esc(r.isin)}), ${esc(r.sector)}">
        <span class="rt-rank">${i + 1}</span>
        <span class="rt-tk">${esc(r.ticker)}</span>
        <span class="rt-track"><span class="rt-bar" style="width:${w.toFixed(1)}%;background:${col}"></span><span class="rt-bar-name">${esc(r.name)}</span></span>
        <span class="rt-val ${tone(r[k])}">${r[k].toFixed(1)}%</span>
      </a>`;
    }).join("");
  }

  function renderTable(rows) {
    $("retHead").innerHTML = COLS.map((c) => {
      const cls = [c.num ? "num-r" : "", c.key === state.period ? "rt-sel" : "",
        c.key === state.sort ? (state.dir > 0 ? "sorted-asc" : "sorted-desc") : ""].filter(Boolean).join(" ");
      const attr = c.sort === false ? "" : ` data-ret-sort="${c.key}"`;
      return `<th class="${cls}"${attr}${c.title ? ` title="${esc(c.title)}"` : ""}>${c.label}</th>`;
    }).join("");
    const list = sorted(rows, state.sort, state.dir);
    const shown = list.slice(0, state.limit);
    $("retBody").innerHTML = shown.map((r, i) => `<tr>
        <td class="num-r rt-dim">${i + 1}</td>
        <td><a class="rt-link" href="https://www.justetf.com/uk/etf-profile.html?isin=${esc(r.isin)}" target="_blank" rel="noopener" title="justETF profile, ${esc(r.isin)}, T212 ${esc(r.t212)}">${esc(r.ticker)}</a></td>
        <td class="rt-name" title="${esc(r.name)}">${esc(r.name)}</td>
        <td class="rt-dim"><span class="gv-chip-dot rt-dot" style="background:${SECTOR_COLORS[r.sector] || "#8c8c8c"}"></span>${esc(r.sector)}</td>
        ${PERIODS.map(([k]) => `<td class="num-r ${tone(r[k])}${k === state.period ? " rt-sel" : ""}">${fmt(r[k])}</td>`).join("")}
        <td class="num-r ${tone(r.rmax)}">${fmt(r.rmax)}</td>
        <td class="num-r rt-neg">${fmt(r.mdd)}</td>
        <td class="rt-dim">${esc(r.since)}</td>
      </tr>`).join("");
    const more = $("retMore");
    const left = list.length - state.limit;
    more.style.display = left > 0 ? "" : "none";
    more.textContent = left > 0 ? `Show ${Math.min(PAGE, left)} more (${left} hidden)` : "";
  }

  function render() {
    if (!state.data) return;
    const rows = visible();
    document.querySelectorAll("[data-ret-period]").forEach((b) => b.classList.toggle("active", b.dataset.retPeriod === state.period));
    $("retDedupe").classList.toggle("active", state.dedupe);
    $("retDedupe").setAttribute("aria-pressed", String(state.dedupe));
    $("retCount").textContent = `${rows.length} of ${state.rows.length} ETFs`;
    $("retAsof").textContent = `GBP TR to ${niceDate(state.data.asof)}`;
    renderChips();
    renderBars(rows);
    renderTable(rows);
  }

  function toCsv() {
    const head = ["ticker", "t212", "isin", "name", "type", ...PERIODS.map((p) => p[1]), "since_start", "worst_fall", "data_from"];
    const q = (s) => `"${String(s == null ? "" : s).replace(/"/g, '""')}"`;
    const lines = sorted(visible(), state.sort, state.dir).map((r) => [r.ticker, r.t212, r.isin, r.name, r.sector,
      ...PERIODS.map(([k]) => r[k]), r.rmax, r.mdd, r.since].map(q).join(","));
    const blob = new Blob([[head.join(","), ...lines].join("\n")], { type: "text/csv" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `etf_returns_${state.data.asof}.csv`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }

  function wire() {
    if (state.wired) return;
    state.wired = true;
    document.querySelectorAll("[data-ret-period]").forEach((b) => b.addEventListener("click", () => {
      state.period = b.dataset.retPeriod;
      state.sort = state.period;
      state.dir = -1;
      state.limit = PAGE;
      render();
    }));
    $("retHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("[data-ret-sort]");
      if (!th) return;
      const k = th.dataset.retSort;
      if (state.sort === k) state.dir = -state.dir;
      else { state.sort = k; state.dir = ["ticker", "name", "sector", "since"].indexOf(k) >= 0 ? 1 : -1; }
      if (PERIODS.some((p) => p[0] === k)) state.period = k;
      render();
    });
    $("retChips").addEventListener("click", (ev) => {
      const chip = ev.target.closest("[data-ret-sector],[data-ret-preset]");
      if (!chip) return;
      const all = [...new Set(state.rows.map((r) => r.sector))];
      if (chip.dataset.retPreset === "reset") state.sectors = new Set(all.filter((s) => OFF_BY_DEFAULT.indexOf(s) < 0));
      else if (chip.dataset.retPreset === "equity") {
        state.sectors = new Set(["Broad market", "Factor / style", "Sector", "Technology", "Thematic", "Property", "Infrastructure"]);
      } else {
        const s = chip.dataset.retSector;
        if (state.sectors.has(s)) state.sectors.delete(s);
        else state.sectors.add(s);
      }
      state.limit = PAGE;
      render();
    });
    let t = null;
    $("retSearch").addEventListener("input", (ev) => {
      clearTimeout(t);
      t = setTimeout(() => { state.q = ev.target.value; state.limit = PAGE; render(); }, 120);
    });
    $("retDedupe").addEventListener("click", () => { state.dedupe = !state.dedupe; render(); });
    $("retMore").addEventListener("click", () => { state.limit += PAGE; render(); });
    $("retCsv").addEventListener("click", () => { if (state.data) toCsv(); });
  }

  function activate() {
    wire();
    if (state.data) { render(); return; }
    $("retBars").innerHTML = `<div class="rt-empty">Loading returns...</div>`;
    load().then(render).catch((err) => {
      $("retBars").innerHTML = `<div class="rt-empty">Could not load data/etf_returns.json: ${esc(err.message)}</div>`;
    });
  }

  window.SDReturns = { activate };
})();
