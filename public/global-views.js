/* SD Desk Global Radar views: Countries (world map + channel table), Macro (bond curves,
   commodities, crypto) and Scanner (~875 index constituents plus T212 ETFs and AIC trusts). Every row opens ChartModal. */
(function (root) {
  "use strict";

  const M = root.SDMath;
  const C = root.SDCharts;
  const U = root.SDModalUtils;

  const DATA_MACRO = "./data/global_macro.json";
  const DATA_STOCKS = "./data/global_stocks.json";
  const DATA_FUNDS = "./data/global_funds.json";
  const DATA_MAP = "./data/world_map.json";

  const UNMAPPED_FILL = "#111111";
  const UNMAPPED_STROKE = "#222222";

  const Z_SCALE = [
    { max: -2.0, fill: "#056656", label: "<= -2" },
    { max: -1.0, fill: "#089981", label: "-2 to -1" },
    { max: 0.0, fill: "#134e4a", label: "-1 to 0" },
    { max: 1.0, fill: "#2a2e39", label: "0 to +1" },
    { max: 1.5, fill: "#b45309", label: "+1 to +1.5" },
    { max: 2.0, fill: "#cc2f3c", label: "+1.5 to +2" },
    { max: Infinity, fill: "#f23645", label: ">= +2" },
  ];

  const ZONES = [
    { id: "b4", label: "below -4", test: (z) => z <= -4, c: "#a3163a" },
    { id: "34", label: "-3 to -4", test: (z) => z <= -3 && z > -4, c: "#f23645" },
    { id: "13", label: "-1 to -3", test: (z) => z <= -1 && z > -3, c: "#f7525f" },
    { id: "m1", label: "mean to -1", test: (z) => z < 0 && z > -1, c: "#f59e0b" },
    { id: "01", label: "mean to +1", test: (z) => z >= 0 && z < 1, c: "#f59e0b" },
    { id: "12", label: "+1 to +2", test: (z) => z >= 1 && z < 2, c: "#22d3ee" },
    { id: "a2", label: "above +2", test: (z) => z >= 2, c: "#2962ff" },
  ];

  const INDEX_TABS = [
    { code: "ALL", label: "All" },
    { code: "SP500", label: "S&P 500" },
    { code: "FTSE100", label: "FTSE 100" },
    { code: "SX50E", label: "Euro Stoxx 50" },
    { code: "N225", label: "Nikkei 225" },
    { code: "FUNDS", label: "ETFs & Trusts" },
  ];

  const CURVE_ROWS = [
    { issuer: "UK", label: "UK Gilts" },
    { issuer: "US", label: "US Treasuries" },
    { issuer: "Euro", label: "Euro Govts" },
  ];
  const CURVE_COLS = [
    { tenor: "Short", label: "Short 1-3y" },
    { tenor: "Medium", label: "Medium 7-10y" },
    { tenor: "Long", label: "Long 15-20y+" },
    { tenor: "Linker", label: "Linkers / TIPS" },
  ];

  const state = {
    macro: null,
    stocks: null,
    map: null,
    pending: {},
    ctry: { lookback: "max", scale: "log", group: "All", sort: "z", dir: 1, hover: null },
    mac: { lookback: "max", scale: "log" },
    scan: {
      index: "ALL", q: "", sector: "", rmin: 0.7, lookback: "2500", scale: "log",
      zones: new Set(), sort: "z", dir: 1, shown: 300,
      // Tick-box filters. Each set holds the values the viewer unticked.
      f: { kind: new Set(), type: new Set(), venue: new Set(), cls: new Set(),
           stack: new Set(), fib: new Set(), hideHedged: false, hideEsg: false, minYears: 0 },
    },
  };
  let lastScanRows = [];

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const fmtVal = U.fmtVal;
  const num = (v, d) => (v == null || !Number.isFinite(v) ? "-" : v.toFixed(d == null ? 2 : d));
  const signed = (v, d) => (v == null || !Number.isFinite(v) ? "-" : `${v >= 0 ? "+" : ""}${v.toFixed(d == null ? 2 : d)}`);

  function zCls(z) {
    if (z == null) return "";
    if (z <= 0.0) return "z-low";
    if (z < 1.0) return "z-mid";
    if (z < 1.5) return "z-warm";
    return "z-hot";
  }

  /* Chande Trend Meter (rebuilt, ctm.py). StockCharts zones: 90+ very strong up,
     80-90 strong up, 60-80 weak up, 20-60 flat or weak down, under 20 strong down. */
  function ctmCls(v) {
    if (v == null || !Number.isFinite(v)) return "";
    if (v >= 90) return "ctm-vs";
    if (v >= 80) return "ctm-s";
    if (v >= 60) return "ctm-w";
    if (v >= 20) return "ctm-f";
    return "ctm-d";
  }
  function ctmCell(v, tf) {
    if (v == null || !Number.isFinite(v)) return `<td class="num-r" style="color:var(--tv-dim)" title="Needs 101 ${tf} bars">-</td>`;
    return `<td class="num-r ctm-tag ${ctmCls(v)}">${v.toFixed(1)}</td>`;
  }
  const CTM_TIP = { d: "daily", w: "weekly", m: "monthly" };
  const ctmCells = (obj) => ["d", "w", "m"].map((k) => ctmCell(obj ? obj[k] : null, CTM_TIP[k])).join("");

  function zFill(z) {
    if (z == null || !Number.isFinite(z)) return UNMAPPED_FILL;
    for (let i = 0; i < Z_SCALE.length; i++) {
      if (z <= Z_SCALE[i].max) return Z_SCALE[i].fill;
    }
    return Z_SCALE[Z_SCALE.length - 1].fill;
  }

  function statKey(s) {
    return `${s.lookback === "2500" ? "d2500" : "max"}_${s.scale}`;
  }

  function barWord(s) {
    return s.lookback === "2500" ? "1D" : "1W";
  }

  /* Inline SD strip plot: axis, band ticks and the live marker. */
  function strip(z, lo, hi) {
    if (z == null || !Number.isFinite(z)) return "";
    const span = hi - lo;
    const pos = (v) => Math.max(0, Math.min(100, ((v - lo) / span) * 100));
    const ticks = [[-4, "#a3163a"], [-3, "#f23645"], [0, "#f59e0b"], [1, "#22d3ee"], [2, "#2962ff"]]
      .filter(([v]) => v >= lo && v <= hi)
      .map(([v, col]) => `<span class="gv-strip-t" style="left:${pos(v)}%;background:${col}"></span>`).join("");
    const off = z > hi || z < lo;
    const col = z >= 2 ? "#2962ff" : z >= 1 ? "#22d3ee" : z > -1 ? "#dbdbdb" : z > -3 ? "#f23645" : "#a3163a";
    return `<span class="gv-strip" aria-hidden="true"><span class="gv-strip-ax"></span>${ticks}` +
      `<span class="gv-strip-m${off ? " off" : ""}" style="left:${pos(z)}%;background:${col}"></span></span>`;
  }

  function tip() {
    let el = $("gvTip");
    if (!el) {
      el = document.createElement("div");
      el.id = "gvTip";
      el.className = "gv-tip";
      document.body.appendChild(el);
    }
    return el;
  }

  function showTip(html, x, y) {
    const el = tip();
    el.innerHTML = html;
    el.style.display = "block";
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    el.style.left = `${Math.max(6, Math.min(window.innerWidth - w - 6, x + 14))}px`;
    el.style.top = `${Math.max(6, Math.min(window.innerHeight - h - 6, y + 14))}px`;
  }

  function hideTip() {
    const el = $("gvTip");
    if (el) el.style.display = "none";
  }

  /* ---------------------------------------------------------------- data loading */

  async function loadJson(url) {
    const bust = url.includes("world_map.json") ? url : `${url}?t=${Date.now()}`;
    const res = await fetch(bust, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status} for ${url}`);
    return res.json();
  }

  function once(key, loader) {
    if (!state.pending[key]) state.pending[key] = loader();
    return state.pending[key];
  }

  async function ensureMacro() {
    if (state.macro) return state.macro;
    state.macro = await once("macro", () => loadJson(DATA_MACRO));
    return state.macro;
  }

  async function ensureMap() {
    if (state.map) return state.map;
    state.map = await once("map", () => loadJson(DATA_MAP));
    return state.map;
  }

  async function ensureStocks() {
    if (state.stocks) return state.stocks;
    state.stocks = await once("scanMerged", loadScanRows);
    return state.stocks;
  }

  async function loadScanRows() {
    const [raw, funds] = await Promise.all([
      once("stocks", () => loadJson(DATA_STOCKS)),
      once("funds", () => loadJson(DATA_FUNDS)).catch(() => null),
    ]);
    // Funds (T212 ETFs and AIC trusts) live in their own file with two extra fields.
    // Merge them into one row list with one field order.
    const fields = raw.fields.slice();
    if (funds && Array.isArray(funds.rows)) {
      funds.fields.forEach((f) => { if (fields.indexOf(f) < 0) fields.push(f); });
      const pos = funds.fields.map((f) => fields.indexOf(f));
      funds.rows.forEach((r) => {
        const out = new Array(fields.length).fill("");
        r.forEach((v, i) => { out[pos[i]] = v; });
        raw.rows.push(out);
      });
      raw.crossings = (raw.crossings || []).concat(funds.crossings || []);
      raw.total = raw.rows.length;
      if (funds.asof && funds.asof > (raw.asof || "")) raw.asof = funds.asof;
    }
    raw.fields = fields;
    const F = {};
    fields.forEach((f, i) => { F[f] = i; });
    const SF = {};
    (raw.stat_fields || ["z", "dz", "r", "n", "trend_pct", "mean_now", "mean_1y", "to_mean_1y_pct", "sd"])
      .forEach((f, i) => { SF[f] = i; });
    raw._F = F;
    raw._SF = SF;
    return raw;
  }

  function tupleToBlock(tuple, SF) {
    if (!tuple) return null;
    const b = {};
    Object.keys(SF).forEach((k) => { b[k] = tuple[SF[k]]; });
    return b;
  }

  /* ---------------------------------------------------------------- chart modal */

  function openInstrument(row, lookback) {
    if (!row._weekly) row._weekly = U.expandSeries(row.weekly);
    if (!row._daily) row._daily = U.expandSeries(row.daily_2500);
    root.SDModal.open({
      kind: "series",
      title: `${row.name}`,
      subtitle: `${row.country || row.category || ""} · ${row.yf_used} · ${row.currency} · weekly since ${row.start_year}`,
      yf: row.yf_used,
      currency: row.currency,
      weekly: row._weekly,
      daily: row._daily,
      has2500: Boolean(row._daily && row._daily.c.length),
      lookback: lookback || "max",
    });
  }

  function openStock(row) {
    const F = state.stocks._F;
    const SF = state.stocks._SF;
    const blocks = {
      d2500_log: tupleToBlock(row[F.d2500_log], SF),
      d2500_lin: tupleToBlock(row[F.d2500_lin], SF),
      max_log: tupleToBlock(row[F.max_log], SF),
      max_lin: tupleToBlock(row[F.max_lin], SF),
    };
    root.SDModal.open({
      kind: "points",
      title: `${row[F.ticker]} · ${row[F.name]}`,
      subtitle: `${row[F.kind] ? (row[F.kind] === "IT" ? "Investment trust" : "ETF") : row[F.index]} · ${row[F.detail] || row[F.sector] || "-"} · ${row[F.currency]}`,
      yf: row[F.ticker],
      currency: row[F.currency],
      points: { t0: row[F.w0], t1: row[F.w1], c: row[F.px] },
      blocks,
      windowCalDays: state.stocks.window_2500_calendar_days || 3624,
      has2500: Boolean(blocks.d2500_log),
      lookback: blocks.d2500_log ? state.scan.lookback : "max",
    });
  }

  /* ---------------------------------------------------------------- countries */

  function countryRows() {
    const key = statKey(state.ctry);
    return state.macro.countries.map((row) => ({ row, st: row.stats[key] || null }));
  }

  function renderLegend() {
    const el = $("ctryLegend");
    if (!el) return;
    el.innerHTML = Z_SCALE.map((s) => `<span class="gv-leg"><i style="background:${s.fill}"></i>${s.label}</span>`).join("")
      + `<span class="gv-leg gv-leg-note">live SD</span>`;
  }

  function countryTipHtml(row, st) {
    if (!st) return `<b>${esc(row.country)}</b><div class="gv-tip-sub">${esc(row.name)} · no fit for this window</div>`;
    return `<b>${esc(row.country)}</b>
      <div class="gv-tip-sub">${esc(row.name)} · ${esc(row.yf_used)}</div>
      <div class="gv-tip-grid">
        <span>Close</span><span>${fmtVal(row.close)} ${esc(row.currency)}</span>
        <span>Live Z</span><span class="${zCls(st.z)}">${signed(st.z)} SD</span>
        <span>R</span><span>${num(st.r, 3)}</span>
        <span>Trend/yr</span><span class="${st.trend_pct >= 0 ? "up" : "dn"}">${signed(st.trend_pct, 1)}%</span>
        <span>To +1Y Mean</span><span class="${st.to_mean_1y_pct >= 0 ? "up" : "dn"}">${signed(st.to_mean_1y_pct, 1)}%</span>
      </div>`;
  }

  function renderMap() {
    const host = $("ctryMap");
    if (!host || !state.map) return;
    const byIso = {};
    countryRows().forEach((e) => {
      if (state.ctry.group === "All" || e.row.group === state.ctry.group) byIso[e.row.iso2] = e;
    });
    const codes = Object.keys(state.map.countries);
    const parts = codes.map((iso) => {
      const geo = state.map.countries[iso];
      const e = byIso[iso];
      const fill = e ? zFill(e.st ? e.st.z : null) : UNMAPPED_FILL;
      const cls = `gv-c${e ? " live" : ""}${geo.marker ? " marker" : ""}`;
      return `<path class="${cls}" data-iso="${iso}" fill="${fill}" stroke="${e ? "#303030" : UNMAPPED_STROKE}" d="${geo.d}"></path>`;
    });
    host.innerHTML = `<svg viewBox="${state.map.view_box}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="World index channel map">${parts.join("")}</svg>`;

    const svg = host.querySelector("svg");
    svg.addEventListener("mousemove", (ev) => {
      const p = ev.target.closest("path[data-iso]");
      const iso = p && p.dataset.iso;
      const e = iso ? byIso[iso] : null;
      svg.querySelectorAll("path.hot").forEach((x) => x.classList.remove("hot"));
      if (!e) { hideTip(); return; }
      p.classList.add("hot");
      showTip(countryTipHtml(e.row, e.st), ev.clientX, ev.clientY);
    });
    svg.addEventListener("mouseleave", () => {
      svg.querySelectorAll("path.hot").forEach((x) => x.classList.remove("hot"));
      hideTip();
    });
    svg.addEventListener("click", (ev) => {
      const p = ev.target.closest("path[data-iso]");
      const e = p && byIso[p.dataset.iso];
      if (e) openInstrument(e.row, state.ctry.lookback);
    });
  }

  const CTRY_COLS = [
    { key: "country", label: "Country" },
    { key: "name", label: "Index" },
    { key: "group", label: "Group" },
    { key: "close", label: "Close", num: true },
    { key: "z", label: "Live Z", num: true },
    { key: "dz", label: "ΔZ", num: true },
    { key: "strip", label: "Channel Strip", nosort: true },
    { key: "r", label: "R", num: true },
    { key: "trend_pct", label: "Trend / yr", num: true },
    { key: "to_mean_1y_pct", label: "To +1Y Mean", num: true },
    { key: "ctm_d", label: "CTM D", num: true, tip: "Chande Trend Meter on daily bars" },
    { key: "ctm_w", label: "CTM W", num: true, tip: "Chande Trend Meter on weekly bars" },
    { key: "ctm_m", label: "CTM M", num: true, tip: "Chande Trend Meter on monthly bars (needs about 8.5 years)" },
  ];

  function ctrySortValue(entry, key) {
    if (key === "country" || key === "name" || key === "group") return entry.row[key];
    if (key === "close") return entry.row.close;
    if (key.startsWith("ctm_")) return entry.row.ctm ? entry.row.ctm[key.slice(4)] : null;
    return entry.st ? entry.st[key] : null;
  }

  function renderCountryTable() {
    const head = $("ctryHead");
    const body = $("ctryBody");
    if (!head || !body) return;
    head.innerHTML = CTRY_COLS.map((c) => {
      const label = c.key === "dz" ? `${barWord(state.ctry)} ΔZ` : c.label;
      const sorted = c.key === state.ctry.sort ? (state.ctry.dir > 0 ? " sorted-asc" : " sorted-desc") : "";
      return `<th class="${c.num ? "num-r" : ""}${sorted}"${c.tip ? ` title="${c.tip}"` : ""}${c.nosort ? "" : ` data-ctry-sort="${c.key}"`}>${label}</th>`;
    }).join("");

    let rows = countryRows();
    if (state.ctry.group !== "All") rows = rows.filter((e) => e.row.group === state.ctry.group);
    const key = state.ctry.sort;
    rows.sort((a, b) => {
      const x = ctrySortValue(a, key);
      const y = ctrySortValue(b, key);
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * state.ctry.dir;
    });

    body.innerHTML = rows.map((e) => {
      const r = e.row;
      const s = e.st;
      const z = s ? s.z : null;
      return `<tr data-ctry-id="${esc(r.id)}">
        <td><span class="gv-swatch" style="background:${zFill(z)}"></span><strong style="color:#fff">${esc(r.country)}</strong></td>
        <td style="color:var(--tv-muted)">${esc(r.name)}${r.used_fallback ? ` <span class="gv-tag" title="Primary ticker had too little history">via ${esc(r.yf_used)}</span>` : ""}</td>
        <td style="color:var(--tv-dim)">${esc(r.group)}</td>
        <td class="num-r">${fmtVal(r.close)}</td>
        <td class="num-r z-tag ${zCls(z)}">${s ? signed(z) + " SD" : "-"}</td>
        <td class="num-r ${s && s.dz != null ? (s.dz >= 0 ? "up" : "dn") : ""}">${s ? signed(s.dz) : "-"}</td>
        <td>${strip(z, -4, 2)}</td>
        <td class="num-r">${s ? num(s.r, 3) : "-"}</td>
        <td class="num-r ${s && s.trend_pct >= 0 ? "up" : "dn"}">${s ? signed(s.trend_pct, 1) + "%" : "-"}</td>
        <td class="num-r ${s && s.to_mean_1y_pct >= 0 ? "up" : "dn"}">${s ? signed(s.to_mean_1y_pct, 1) + "%" : "-"}</td>
        ${ctmCells(r.ctm)}
      </tr>`;
    }).join("");
  }

  function renderCountries() {
    renderLegend();
    renderMap();
    renderCountryTable();
    const tag = $("ctryAsof");
    if (tag) tag.textContent = `${state.macro.counts.countries} indices · Yahoo ${state.macro.asof}`;
  }

  /* ---------------------------------------------------------------- macro */

  function macroRows(category) {
    const key = statKey(state.mac);
    return state.macro.macro
      .filter((r) => r.category === category)
      .map((row) => ({ row, st: row.stats[key] || null }));
  }

  function renderBondMatrix() {
    const host = $("bondMatrix");
    if (!host) return;
    const key = statKey(state.mac);
    const byCell = {};
    state.macro.macro.filter((r) => r.category === "bond").forEach((r) => {
      byCell[`${r.issuer}|${r.tenor}`] = r;
    });
    const header = `<div class="gv-mx-head"></div>` +
      CURVE_COLS.map((c) => `<div class="gv-mx-head">${c.label}</div>`).join("");
    const body = CURVE_ROWS.map((rw) => {
      const cells = CURVE_COLS.map((cl) => {
        const r = byCell[`${rw.issuer}|${cl.tenor}`];
        if (!r) return `<div class="gv-mx-cell empty"><div class="gv-mx-tenor">${esc(cl.label)}</div>-</div>`;
        const s = r.stats[key];
        const z = s ? s.z : null;
        return `<div class="gv-mx-cell" data-macro-id="${esc(r.id)}" style="border-left:2px solid ${zFill(z)}">
          <div class="gv-mx-tenor">${esc(cl.label)}</div>
          <div class="gv-mx-tk">${esc(r.yf_used)}</div>
          <div class="gv-mx-z ${zCls(z)}">${s ? signed(z) + " SD" : "-"}</div>
          <div class="gv-mx-s">Trend ${s ? signed(s.trend_pct, 1) + "%/yr" : "-"}</div>
          <div class="gv-mx-s">To +1Y Mean ${s ? signed(s.to_mean_1y_pct, 1) + "%" : "-"}</div>
        </div>`;
      }).join("");
      return `<div class="gv-mx-head row">${rw.label}</div>${cells}`;
    }).join("");
    host.innerHTML = header + body;
  }

  function macroTableRows(category) {
    return macroRows(category).sort((a, b) => {
      const x = a.st ? a.st.z : 99;
      const y = b.st ? b.st.z : 99;
      return x - y;
    }).map((e) => {
      const r = e.row;
      const s = e.st;
      const z = s ? s.z : null;
      const since = r.category === "crypto" ? ` <span class="gv-tag">since ${r.start_year}</span>` : "";
      return `<tr data-macro-id="${esc(r.id)}">
        <td><span class="gv-swatch" style="background:${zFill(z)}"></span><strong style="color:#fff">${esc(r.name)}</strong>${since}</td>
        <td style="color:var(--tv-muted)">${esc(r.yf_used)}</td>
        <td class="num-r">${fmtVal(r.close)}</td>
        <td class="num-r z-tag ${zCls(z)}">${s ? signed(z) + " SD" : "-"}</td>
        <td class="num-r ${s && s.dz != null ? (s.dz >= 0 ? "up" : "dn") : ""}">${s ? signed(s.dz) : "-"}</td>
        <td>${strip(z, -4, 2)}</td>
        <td class="num-r">${s ? num(s.r, 3) : "-"}</td>
        <td class="num-r ${s && s.trend_pct >= 0 ? "up" : "dn"}">${s ? signed(s.trend_pct, 1) + "%" : "-"}</td>
        <td class="num-r">${s ? fmtVal(s.mean_1y) : "-"}</td>
        <td class="num-r ${s && s.to_mean_1y_pct >= 0 ? "up" : "dn"}">${s ? signed(s.to_mean_1y_pct, 1) + "%" : "-"}</td>
        ${ctmCells(r.ctm)}
      </tr>`;
    }).join("");
  }

  function renderMacro() {
    renderBondMatrix();
    const commod = $("commodBody");
    const crypto = $("cryptoBody");
    if (commod) commod.innerHTML = macroTableRows("commodity");
    if (crypto) crypto.innerHTML = macroTableRows("crypto");
    document.querySelectorAll(".gv-dz-head").forEach((el) => { el.textContent = `${barWord(state.mac)} ΔZ`; });
    const tag = $("macroAsof");
    if (tag) tag.textContent = `${state.macro.counts.macro} instruments · Yahoo ${state.macro.asof}`;
  }

  /* ---------------------------------------------------------------- scanner */

  const SCAN_COLS = [
    { key: "rank", label: "#", num: true, nosort: true },
    { key: "ticker", label: "Ticker" },
    { key: "name", label: "Name" },
    { key: "index", label: "Index" },
    { key: "sector", label: "Sector / type" },
    { key: "hist", label: "History", num: true },
    { key: "z", label: "Live Z", num: true },
    { key: "dz", label: "ΔZ", num: true },
    { key: "strip", label: "Channel Strip", nosort: true },
    { key: "r", label: "R", num: true },
    { key: "trend_pct", label: "Trend / yr", num: true },
    { key: "close", label: "Close", num: true },
    { key: "mean_now", label: "Mean", num: true },
    { key: "ctm_d", label: "CTM D", num: true, tip: "Chande Trend Meter on daily bars. Click to sort, click again to flip." },
    { key: "ctm_w", label: "CTM W", num: true, tip: "Chande Trend Meter on weekly bars. Click to sort, click again to flip." },
    { key: "ctm_m", label: "CTM M", num: true, tip: "Chande Trend Meter on monthly bars (needs about 8.5 years). Click to sort, click again to flip." },
    { key: "rib", label: "Ribbon M", num: true, tip: "Monthly EMA ribbon 50/100/150/200/250, score 0-100: half the share of live EMAs below the close, half the share of EMA pairs in bullish order. Colour is the stack. EMA n needs n months of history. Click to sort." },
    { key: "fib_r", label: "Fib M", num: true, tip: "Close on the monthly Auto Fib over 150 months. Uptrend: 0 at the swing high, 1 at the low, buy zone 0.382-0.618. Downtrend: 0 at the low, 1 at the high, sell zone 0.382-0.618. Click to sort." },
  ];

  /* Monthly EMA ribbon and Auto Fib (ema_fib.py). Codes: rib_st B/X/R = bull, mixed, bear
     stack over the live EMAs, W = under 2 EMAs. fib_dir U/D. */
  const RIB_EMAS = [50, 100, 150, 200, 250];
  const STACK_NAME = { B: "Bull stack", X: "Mixed", R: "Bear stack", W: "Under 2 EMAs" };
  const FIB_ORDER = ["Near high", "Shallow pullback", "Buy zone", "Deep pullback", "Near low",
    "Weak bounce", "Sell zone", "Strong bounce", "Near high (downtrend)", "Near low (downtrend)"];
  function stackOf(row) {
    const F = state.stocks._F;
    return F.rib_st == null || row[F.rib_st] == null ? null : STACK_NAME[row[F.rib_st]];
  }
  function fibOf(row) {
    const F = state.stocks._F;
    const r = F.fib_r == null ? null : row[F.fib_r];
    if (r == null) return null;
    if (row[F.fib_dir] === "U") {
      return r < 0.236 ? "Near high" : r < 0.382 ? "Shallow pullback" : r <= 0.618 ? "Buy zone" : r <= 0.786 ? "Deep pullback" : "Near low";
    }
    return r < 0.236 ? "Near low (downtrend)" : r < 0.382 ? "Weak bounce" : r <= 0.618 ? "Sell zone" : r <= 0.786 ? "Strong bounce" : "Near high (downtrend)";
  }
  function ribCell(row) {
    const F = state.stocks._F;
    const v = F.rib == null ? null : row[F.rib];
    const st = F.rib_st == null ? null : row[F.rib_st];
    if (st == null) return `<td class="num-r" style="color:var(--tv-dim)">-</td>`;
    const ev = row[F.rib_ev], ab = row[F.rib_ab];
    const pc = (x) => (x == null ? "n/a" : `${x >= 0 ? "+" : ""}${x.toFixed(1)}%`);
    const tip = ev ? `${STACK_NAME[st]} over EMA ${RIB_EMAS.slice(0, ev).join("/")} (months). Close above ${ab} of ${ev}. `
      + `vs EMA 50 ${pc(row[F.rib_d50])}, vs EMA 200 ${pc(row[F.rib_d200])}, vs EMA ${RIB_EMAS[ev - 1]} ${pc(row[F.rib_dslow])}`
      : "Under 50 months of history: no monthly EMA yet";
    return `<td class="num-r rf-tag rf-${st}" title="${esc(tip)}">${v == null ? "-" : v.toFixed(0)}<span class="rf-sub">${ev ? `${ab}/${ev}` : ""}</span></td>`;
  }
  function fibCell(row) {
    const F = state.stocks._F;
    const r = F.fib_r == null ? null : row[F.fib_r];
    if (r == null) return `<td class="num-r" style="color:var(--tv-dim)">-</td>`;
    const lab = fibOf(row);
    const up = row[F.fib_dir] === "U";
    const cls = lab === "Buy zone" ? "rf-buy" : lab === "Sell zone" ? "rf-sell" : lab === "Near high" ? "rf-high" : "";
    const tip = `${up ? "Uptrend" : "Downtrend"} · ${lab} · swing high ${row[F.fib_hd]}, swing low ${row[F.fib_ld]} (150-month window)`;
    return `<td class="num-r rf-tag ${cls}" title="${esc(tip)}">${r.toFixed(2)} <span class="${up ? "up" : "dn"}">${up ? "▲" : "▼"}</span><span class="rf-sub">${esc(lab.replace(" (downtrend)", ""))}</span></td>`;
  }

  function scanBlock(row) {
    const F = state.stocks._F;
    const SF = state.stocks._SF;
    return tupleToBlock(row[F[statKey(state.scan)]], SF);
  }

  /* Row characteristics for the History column and the tick-box filters */
  const YEAR_MS = 365.25 * 86400000;
  function histYears(row) {
    const F = state.stocks._F;
    const a = Date.parse(row[F.w0]);
    const b = Date.parse(row[F.w1]);
    return Number.isFinite(a) && Number.isFinite(b) ? (b - a) / YEAR_MS : null;
  }
  function kindOf(row) {
    const k = row[state.stocks._F.kind];
    return k === "ETF" ? "ETF" : k === "IT" ? "Trust" : "Stock";
  }
  function venueOf(row) {
    const t = String(row[state.stocks._F.ticker]);
    const dot = t.lastIndexOf(".");
    const suf = dot > 0 ? t.slice(dot + 1).toUpperCase() : "";
    if (suf === "L") return "London";
    if (suf === "T") return "Tokyo";
    if (["DE", "AS", "PA", "MI", "SW", "MC", "BR", "HE", "IR", "LS", "VI", "F"].indexOf(suf) >= 0) return "Europe";
    return suf ? "Other" : "US";
  }
  function classOf(row) {
    if (kindOf(row) !== "ETF") return null;
    const n = String(row[state.stocks._F.name]);
    if (/\(acc\)|\bacc\b|accumulat/i.test(n)) return "Accumulating";
    if (/\(dist\)|\bdist\b|distribut|\(inc\)|\(dis\)/i.test(n)) return "Distributing";
    return "Not stated";
  }
  const isHedged = (row) => /hedged/i.test(String(row[state.stocks._F.name]));
  const isEsg = (row) => /\b(esg|sri|paris|pab|ctb|climate|screened|sustainab|responsible|low carbon|social|green)/i.test(String(row[state.stocks._F.name]));

  function passFilters(row) {
    const f = state.scan.f;
    const kind = kindOf(row);
    if (f.kind.has(kind)) return false;
    if (kind !== "Stock" && f.type.has(row[state.stocks._F.sector])) return false;
    if (f.venue.has(venueOf(row))) return false;
    const cls = classOf(row);
    if (cls && f.cls.has(cls)) return false;
    if (f.hideHedged && kind !== "Stock" && isHedged(row)) return false;
    if (f.hideEsg && kind !== "Stock" && isEsg(row)) return false;
    if (f.stack.size && f.stack.has(stackOf(row) || "No data")) return false;
    if (f.fib.size && f.fib.has(fibOf(row) || "No data")) return false;
    if (f.minYears > 0) {
      const y = histYears(row);
      if (y == null || y < f.minYears) return false;
    }
    return true;
  }
  function activeFilterCount() {
    const f = state.scan.f;
    return f.kind.size + f.type.size + f.venue.size + f.cls.size + f.stack.size + f.fib.size
      + (f.hideHedged ? 1 : 0) + (f.hideEsg ? 1 : 0) + (f.minYears > 0 ? 1 : 0);
  }

  function tabRows() {
    const F = state.stocks._F;
    return state.stocks.rows.filter((row) => state.scan.index === "ALL" || row[F.index] === state.scan.index);
  }

  function renderFilters() {
    const host = $("scanFilters");
    const btn = $("scanFilterBtn");
    if (!host || !btn) return;
    const n = activeFilterCount();
    btn.innerHTML = `Filters${n ? ` <span class="gv-count">${n}</span>` : ""}`;
    btn.classList.toggle("active", n > 0);
    if (host.hidden) return;
    const rows = tabRows();
    const f = state.scan.f;
    const tally = (fn) => {
      const m = new Map();
      rows.forEach((r) => { const v = fn(r); if (v != null) m.set(v, (m.get(v) || 0) + 1); });
      return m;
    };
    const group = (title, key, counts, order) => {
      const vals = (order || Array.from(counts.keys()).sort()).filter((v) => counts.has(v));
      if (vals.length < 2 && !(vals.length === 1 && f[key].has(vals[0]))) return "";
      return `<fieldset class="gv-fgroup"><legend>${title}</legend>${vals.map((v) =>
        `<label class="gv-fopt"><input type="checkbox" data-fgroup="${key}" data-fval="${esc(v)}"${f[key].has(v) ? "" : " checked"}> ${esc(v)} <span class="gv-fn">${counts.get(v)}</span></label>`).join("")}</fieldset>`;
    };
    const funds = rows.filter((r) => kindOf(r) !== "Stock");
    const typeCounts = new Map();
    funds.forEach((r) => { const v = r[state.stocks._F.sector]; if (v) typeCounts.set(v, (typeCounts.get(v) || 0) + 1); });
    host.innerHTML = `
      <div class="gv-fgrid">
        ${group("Kind", "kind", tally(kindOf), ["Stock", "ETF", "Trust"])}
        ${funds.length ? group("Fund type", "type", typeCounts) : ""}
        ${group("Listing", "venue", tally(venueOf), ["London", "Europe", "US", "Tokyo", "Other"])}
        ${group("ETF share class", "cls", tally(classOf), ["Accumulating", "Distributing", "Not stated"])}
        ${group("Monthly EMA stack", "stack", tally((r) => stackOf(r) || "No data"), ["Bull stack", "Mixed", "Bear stack", "Under 2 EMAs", "No data"])}
        ${group("Monthly Fib reading", "fib", tally((r) => fibOf(r) || "No data"), FIB_ORDER.concat(["No data"]))}
        <fieldset class="gv-fgroup"><legend>Fund features</legend>
          <label class="gv-fopt"><input type="checkbox" data-fflag="hideHedged"${f.hideHedged ? " checked" : ""}> Hide currency-hedged <span class="gv-fn">${funds.filter(isHedged).length}</span></label>
          <label class="gv-fopt"><input type="checkbox" data-fflag="hideEsg"${f.hideEsg ? " checked" : ""}> Hide ESG / screened / climate <span class="gv-fn">${funds.filter(isEsg).length}</span></label>
        </fieldset>
        <fieldset class="gv-fgroup"><legend>Data history</legend>
          <select class="gv-input" id="scanMinHist" aria-label="Minimum data history">
            ${[[0, "Any length"], [3, "3+ years"], [5, "5+ years"], [10, "10+ years"], [15, "15+ years"], [20, "20+ years"]].map(([v, l]) =>
              `<option value="${v}"${f.minYears === v ? " selected" : ""}>${l}</option>`).join("")}
          </select>
        </fieldset>
      </div>
      <div class="gv-factions">
        <button class="tv-tool-btn" type="button" data-fall="on">Tick all</button>
        <button class="tv-tool-btn" type="button" data-freset>Reset filters</button>
      </div>`;
  }

  function scanBase() {
    const F = state.stocks._F;
    return state.stocks.rows.filter((row) => {
      if (state.scan.index !== "ALL" && row[F.index] !== state.scan.index) return false;
      if (!passFilters(row)) return false;
      const b = scanBlock(row);
      if (!b) return false;
      return (b.r == null ? -2 : b.r) >= state.scan.rmin;
    });
  }

  function scanFiltered(base) {
    const F = state.stocks._F;
    const q = state.scan.q.trim().toLowerCase();
    return base.filter((row) => {
      if (q && !String(row[F.ticker]).toLowerCase().includes(q) && !String(row[F.name]).toLowerCase().includes(q)) return false;
      if (state.scan.sector && row[F.sector] !== state.scan.sector) return false;
      if (state.scan.zones.size) {
        const z = scanBlock(row).z;
        if (!ZONES.some((zo) => state.scan.zones.has(zo.id) && zo.test(z))) return false;
      }
      return true;
    });
  }

  function scanSortValue(row, key) {
    const F = state.stocks._F;
    if (key === "ticker" || key === "name" || key === "index" || key === "sector") return row[F[key]];
    if (key === "close") return row[F.close];
    if (key === "hist") return histYears(row);
    if (key.startsWith("ctm_") || key === "rib" || key === "fib_r") return F[key] == null ? null : row[F[key]];
    const b = scanBlock(row);
    return b ? b[key] : null;
  }

  function renderScanTabs() {
    const F = state.stocks._F;
    const host = $("scanTabs");
    if (!host) return;
    host.innerHTML = INDEX_TABS.map((t) => {
      const n = t.code === "ALL" ? state.stocks.rows.length
        : state.stocks.rows.filter((r) => r[F.index] === t.code).length;
      return `<button class="tv-tool-btn${state.scan.index === t.code ? " nav-active" : ""}" data-scan-index="${t.code}">${t.label} <span class="gv-count">${n}</span></button>`;
    }).join("");
  }

  function renderCrossings() {
    const box = $("scanCrossBox");
    if (!box) return;
    const list = state.stocks.crossings || [];
    if (!list.length) { box.hidden = true; return; }
    box.hidden = false;
    $("scanCrossCount").textContent = String(list.length);
    $("scanCrossGrid").innerHTML = list.map((c) =>
      `<button type="button" class="gv-cross-item" data-cross-tk="${esc(c.ticker)}" data-cross-ix="${esc(c.index)}">
        <b>${esc(c.ticker)}</b><span class="${zCls(c.z)}">${signed(c.z)}</span><small>${esc(c.label)}</small>
      </button>`).join("");
  }

  function renderSectorOptions(base) {
    const F = state.stocks._F;
    const sel = $("scanSector");
    if (!sel) return;
    const sectors = Array.from(new Set(base.map((r) => r[F.sector]).filter(Boolean))).sort();
    const current = state.scan.sector;
    sel.innerHTML = `<option value="">All sectors</option>` +
      sectors.map((s) => `<option value="${esc(s)}"${s === current ? " selected" : ""}>${esc(s)}</option>`).join("");
    if (current && !sectors.includes(current)) {
      state.scan.sector = "";
      sel.value = "";
    }
  }

  function renderChips(base) {
    const host = $("scanChips");
    if (!host) return;
    host.innerHTML = ZONES.map((z) => {
      const n = base.filter((r) => z.test(scanBlock(r).z)).length;
      return `<button class="gv-chip" data-scan-zone="${z.id}" aria-pressed="${state.scan.zones.has(z.id)}">
        <span class="gv-chip-dot" style="background:${z.c}"></span>${z.label} · ${n}</button>`;
    }).join("");
  }

  function histCell(row) {
    const y = histYears(row);
    if (y == null) return `<td class="num-r" style="color:var(--tv-dim)">-</td>`;
    const since = String(row[state.stocks._F.w0]).slice(0, 4);
    const col = y < 3 ? "var(--tv-amber)" : y < 5 ? "var(--tv-muted)" : "var(--tv-text)";
    return `<td class="num-r" style="color:${col}" title="Weekly data from ${esc(row[state.stocks._F.w0])} to ${esc(row[state.stocks._F.w1])}">${y.toFixed(1)}y <span class="gv-since">${since}</span></td>`;
  }

  function renderScanner() {
    const F = state.stocks._F;
    renderScanTabs();
    renderCrossings();
    renderFilters();
    const base = scanBase();
    renderSectorOptions(base);
    renderChips(base);

    const rows = scanFiltered(base);
    rows.sort((a, b) => {
      const x = scanSortValue(a, state.scan.sort);
      const y = scanSortValue(b, state.scan.sort);
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * state.scan.dir;
    });
    lastScanRows = rows;

    $("scanHead").innerHTML = SCAN_COLS.map((c) => {
      const label = c.key === "dz" ? `${barWord(state.scan)} ΔZ` : c.label;
      const sorted = c.key === state.scan.sort ? (state.scan.dir > 0 ? " sorted-asc" : " sorted-desc") : "";
      return `<th class="${c.num ? "num-r" : ""}${sorted}"${c.tip ? ` title="${c.tip}"` : ""}${c.nosort ? "" : ` data-scan-sort="${c.key}"`}>${label}</th>`;
    }).join("");

    const shown = rows.slice(0, state.scan.shown);
    $("scanBody").innerHTML = shown.length ? shown.map((row, i) => {
      const b = scanBlock(row);
      const weak = (b.r == null ? 0 : b.r) < 0.7;
      const cross = row[F.cross];
      return `<tr class="${weak ? "gv-weak" : ""}" data-scan-tk="${esc(row[F.ticker])}">
        <td class="num-r gv-rank">${i + 1}</td>
        <td><strong style="color:${weak ? "var(--tv-dim)" : "#fff"}">${esc(row[F.ticker])}</strong>${row[F.kind] ? ` <span class="gv-kind gv-kind-${row[F.kind] === "IT" ? "it" : "etf"}" title="${row[F.kind] === "IT" ? "Investment trust" : "Exchange-traded fund"}">${esc(row[F.kind])}</span>` : ""}</td>
        <td class="gv-nm" title="${esc(row[F.name])}">${esc(row[F.name])}${cross ? ` <span class="gv-tag gv-tag-cross">${esc(cross)}</span>` : ""}${weak ? ' <span class="gv-tag">weak fit</span>' : ""}</td>
        <td style="color:var(--tv-dim)">${esc(row[F.index])}</td>
        <td style="color:var(--tv-muted)" class="gv-nm" title="${esc(row[F.detail] || row[F.sector] || "")}">${esc(row[F.sector] || "-")}</td>
        ${histCell(row)}
        <td class="num-r z-tag ${weak ? "" : zCls(b.z)}">${signed(b.z)} SD</td>
        <td class="num-r ${b.dz != null ? (b.dz >= 0 ? "up" : "dn") : ""}">${signed(b.dz)}</td>
        <td>${strip(b.z, -5, 5)}</td>
        <td class="num-r">${num(b.r, 2)}</td>
        <td class="num-r ${b.trend_pct >= 0 ? "up" : "dn"}">${signed(b.trend_pct, 1)}%</td>
        <td class="num-r">${fmtVal(row[F.close])}</td>
        <td class="num-r">${fmtVal(b.mean_now)}</td>
        ${ctmCells({ d: row[F.ctm_d], w: row[F.ctm_w], m: row[F.ctm_m] })}
        ${ribCell(row)}
        ${fibCell(row)}
      </tr>`;
    }).join("") : `<tr><td colspan="${SCAN_COLS.length}" class="gv-empty">No rows match. Clear the search, a zone chip or lower the R filter.</td></tr>`;

    $("scanCount").textContent = `${rows.length} of ${state.stocks.total} shown`;
    const more = $("scanMore");
    more.hidden = rows.length <= state.scan.shown;
    more.textContent = `Show ${Math.min(300, rows.length - state.scan.shown)} more (${rows.length - state.scan.shown} hidden)`;
    const tag = $("scanAsof");
    if (tag) tag.textContent = `Yahoo ${state.stocks.asof} · scan ${state.stocks.generated_at.replace("T", " ").replace("Z", " UTC")}`;
  }

  function exportCsv() {
    if (!lastScanRows.length) return;
    const F = state.stocks._F;
    const head = ["ticker", "name", "index", "kind", "sector", "detail", "currency", "history_years", "data_from", "window", "scale",
      "sd_position", "delta_z", "pearson_r", "bars", "trend_pct_yr", "close", "mean_now", "mean_1y", "to_mean_1y_pct", "crossing", "ctm_daily", "ctm_weekly", "ctm_monthly",
      "ribbon_m", "ribbon_stack", "ribbon_above", "ribbon_emas", "vs_ema50_pct", "vs_ema200_pct", "vs_slowest_ema_pct",
      "fib_m", "fib_trend", "fib_reading", "fib_swing_high", "fib_swing_low"];
    const win = state.scan.lookback === "2500" ? "2500D" : "Max";
    const sc = state.scan.scale === "log" ? "Log" : "Lin";
    const lines = [head.join(",")].concat(lastScanRows.map((row) => {
      const b = scanBlock(row);
      const hy = histYears(row);
      return [row[F.ticker], row[F.name], row[F.index], row[F.kind], row[F.sector], row[F.detail], row[F.currency],
        hy == null ? null : hy.toFixed(1), row[F.w0], win, sc,
        b.z, b.dz, b.r, b.n, b.trend_pct, row[F.close], b.mean_now, b.mean_1y, b.to_mean_1y_pct, row[F.cross],
        row[F.ctm_d], row[F.ctm_w], row[F.ctm_m],
        row[F.rib], stackOf(row), row[F.rib_ab], row[F.rib_ev], row[F.rib_d50], row[F.rib_d200], row[F.rib_dslow],
        row[F.fib_r], row[F.fib_dir] === "U" ? "Uptrend" : row[F.fib_dir] === "D" ? "Downtrend" : null, fibOf(row), row[F.fib_hd], row[F.fib_ld]]
        .map((v) => (v == null ? "" : `"${String(v).replace(/"/g, '""')}"`)).join(",");
    }));
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `sd-desk-scanner-${state.stocks.asof || "latest"}-${state.scan.index.toLowerCase()}.csv`;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(a.href);
  }

  /* ---------------------------------------------------------------- wiring */

  function setStatus(view, text) {
    const el = $(`gvStatus-${view}`);
    if (el) {
      el.textContent = text || "";
      el.hidden = !text;
    }
    const panel = $(`view-${view}`);
    if (panel) panel.classList.toggle("gv-busy", Boolean(text));
  }

  function bind() {
    const bindToggle = (attr, prop, store, after) => {
      document.querySelectorAll(`[data-${attr}]`).forEach((b) => {
        b.addEventListener("click", () => {
          const camel = attr.replace(/-([a-z])/g, (m, c) => c.toUpperCase());
          store[prop] = b.dataset[camel];
          document.querySelectorAll(`[data-${attr}]`).forEach((x) => x.classList.remove("active"));
          b.classList.add("active");
          after();
        });
      });
    };

    bindToggle("ctry-lb", "lookback", state.ctry, renderCountries);
    bindToggle("ctry-sc", "scale", state.ctry, renderCountries);
    bindToggle("ctry-grp", "group", state.ctry, renderCountries);
    bindToggle("mac-lb", "lookback", state.mac, renderMacro);
    bindToggle("mac-sc", "scale", state.mac, renderMacro);
    bindToggle("scan-lb", "lookback", state.scan, renderScanner);
    bindToggle("scan-sc", "scale", state.scan, renderScanner);

    $("ctryHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("[data-ctry-sort]");
      if (!th) return;
      const k = th.dataset.ctrySort;
      if (state.ctry.sort === k) state.ctry.dir *= -1;
      else { state.ctry.sort = k; state.ctry.dir = (k === "country" || k === "name" || k === "group") ? 1 : (k === "z" ? 1 : -1); }
      renderCountryTable();
    });
    $("ctryBody").addEventListener("click", (ev) => {
      const tr = ev.target.closest("[data-ctry-id]");
      if (!tr) return;
      const row = state.macro.countries.find((r) => r.id === tr.dataset.ctryId);
      if (row) openInstrument(row, state.ctry.lookback);
    });

    document.querySelectorAll("[data-macro-jump]").forEach((b) => {
      b.addEventListener("click", () => {
        const target = $(b.dataset.macroJump);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
    $("view-macro").addEventListener("click", (ev) => {
      const el = ev.target.closest("[data-macro-id]");
      if (!el) return;
      const row = state.macro.macro.find((r) => r.id === el.dataset.macroId);
      if (row) openInstrument(row, state.mac.lookback);
    });

    $("scanTabs").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-scan-index]");
      if (!b) return;
      state.scan.index = b.dataset.scanIndex;
      state.scan.zones.clear();
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanChips").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-scan-zone]");
      if (!b) return;
      const z = b.dataset.scanZone;
      if (state.scan.zones.has(z)) state.scan.zones.delete(z);
      else state.scan.zones.add(z);
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanSearch").addEventListener("input", (ev) => {
      state.scan.q = ev.target.value;
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanSector").addEventListener("change", (ev) => {
      state.scan.sector = ev.target.value;
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanFilterBtn").addEventListener("click", () => {
      const host = $("scanFilters");
      host.hidden = !host.hidden;
      $("scanFilterBtn").setAttribute("aria-expanded", String(!host.hidden));
      renderFilters();
    });
    $("scanFilters").addEventListener("change", (ev) => {
      const t = ev.target;
      const f = state.scan.f;
      if (t.dataset.fgroup) {
        const set = f[t.dataset.fgroup];
        if (t.checked) set.delete(t.dataset.fval); else set.add(t.dataset.fval);
      } else if (t.dataset.fflag) {
        f[t.dataset.fflag] = t.checked;
      } else if (t.id === "scanMinHist") {
        f.minYears = Number(t.value);
      } else return;
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanFilters").addEventListener("click", (ev) => {
      const f = state.scan.f;
      if (ev.target.closest("[data-fall]")) {
        ["kind", "type", "venue", "cls", "stack", "fib"].forEach((k) => f[k].clear());
      } else if (ev.target.closest("[data-freset]")) {
        ["kind", "type", "venue", "cls", "stack", "fib"].forEach((k) => f[k].clear());
        f.hideHedged = false; f.hideEsg = false; f.minYears = 0;
      } else return;
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanFit").addEventListener("change", (ev) => {
      state.scan.rmin = Number(ev.target.value);
      state.scan.shown = 300;
      renderScanner();
    });
    $("scanHead").addEventListener("click", (ev) => {
      const th = ev.target.closest("[data-scan-sort]");
      if (!th) return;
      const k = th.dataset.scanSort;
      if (state.scan.sort === k) state.scan.dir *= -1;
      else { state.scan.sort = k; state.scan.dir = (k === "ticker" || k === "name" || k === "index" || k === "sector") ? 1 : (k === "z" ? 1 : -1); }
      renderScanner();
    });
    $("scanBody").addEventListener("click", (ev) => {
      const tr = ev.target.closest("[data-scan-tk]");
      if (!tr) return;
      const F = state.stocks._F;
      const row = state.stocks.rows.find((r) => r[F.ticker] === tr.dataset.scanTk);
      if (row) openStock(row);
    });
    $("scanCrossGrid").addEventListener("click", (ev) => {
      const b = ev.target.closest("[data-cross-tk]");
      if (!b) return;
      state.scan.index = b.dataset.crossIx;
      state.scan.zones.clear();
      state.scan.q = b.dataset.crossTk;
      state.scan.rmin = -2;
      state.scan.shown = 300;
      $("scanSearch").value = state.scan.q;
      $("scanFit").value = "-2";
      renderScanner();
    });
    $("scanMore").addEventListener("click", () => {
      state.scan.shown += 300;
      renderScanner();
    });
    $("scanCsv").addEventListener("click", exportCsv);
  }

  async function activate(view) {
    try {
      if (view === "countries") {
        if (!state.macro || !state.map) setStatus(view, "Loading world index channels...");
        await Promise.all([ensureMacro(), ensureMap()]);
        setStatus(view, "");
        renderCountries();
      } else if (view === "macro") {
        if (!state.macro) setStatus(view, "Loading commodities, crypto and bond curves...");
        await ensureMacro();
        setStatus(view, "");
        renderMacro();
      } else if (view === "scanner") {
        if (!state.stocks) setStatus(view, "Loading global constituent scan...");
        await ensureStocks();
        setStatus(view, "");
        renderScanner();
      }
    } catch (err) {
      setStatus(view, `Could not load the Global Radar feed: ${err.message}`);
    }
  }

  root.SDGlobal = { activate, bind, state };
})(window);
