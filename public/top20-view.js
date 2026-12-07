/* SD Desk Top 20 Rotation View: Global Top 20 Investable Market Cap + 21-Month SMA ATR Zones + Monthly/Weekly Chande Trend Meter (CTM). */
(function (root) {
  "use strict";

  const DATA_URL = "./data/top20_sma.json";

  const state = {
    data: null,
    loading: false,
    sheet: "stocks",     // stocks | etfs
    filter: "all",       // all | zone | deploy | mag7
    sortCol: "rank",     // rank | market_cap_bn | pct_sma | atr_dist | m_ctm | w_ctm | pct_200w
    sortDir: 1,
    selected: null,      // ticker
    ctmTf: "weekly",     // weekly (2Y) | monthly (5Y) — controls both panes together
    hoverIdx: null,      // synced crosshair bar index across price & CTM panes
    bound: false,
  };

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

  function fmtPx(val, cur) {
    if (val == null || !Number.isFinite(val)) return "--";
    if (cur === "KRW") return `₩${Math.round(val).toLocaleString("en-GB")}`;
    if (cur === "GBP") return `£${val.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    const sym = cur === "EUR" ? "€" : cur === "GBX" ? "" : cur === "CHF" ? "CHF " : cur === "DKK" ? "kr " : "$";
    const suf = cur === "GBX" ? "p" : "";
    return `${sym}${val.toLocaleString("en-GB", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}${suf}`;
  }

  function activeBucket() {
    if (!state.data) return { rows: [], picks: [], watching: [], counts: { total: 0, in_zone: 0, deploy: 0 } };
    if (state.sheet === "etfs" && state.data.etfs) return state.data.etfs;
    return state.data;
  }

  function pickDefaultSelection() {
    const b = activeBucket();
    if (!b.rows || !b.rows.length) return null;
    return (b.picks && b.picks[0]) || (b.watching && b.watching[0]) || b.rows[0].ticker;
  }

  function fmtSigned(val, d) {
    if (val == null || !Number.isFinite(val)) return "--";
    return `${val >= 0 ? "+" : ""}${val.toFixed(d == null ? 1 : d)}%`;
  }

  function zoneClass(z) {
    if (z === 4) return "t20-z4";
    if (z === 3) return "t20-z3";
    if (z === 2) return "t20-z2";
    if (z === 1) return "t20-z1";
    if (z === -1) return "t20-zipo";
    return "t20-z0";
  }

  function actionClass(act) {
    if (act === "DEPLOY") return "t20-act-deploy";
    if (act === "OVERRIDE") return "t20-act-override";
    if (act === "WAIT") return "t20-act-wait";
    if (act === "IPO") return "t20-act-ipo";
    return "t20-act-hold";
  }

  function ctmColor(v) {
    if (v == null) return "#707070";
    if (v >= 80) return "#089981";
    if (v >= 60) return "#22c55e";
    if (v >= 45) return "#eab308";
    if (v >= 20) return "#f59e0b";
    return "#f23645";
  }

  function renderCtmBadge(obj) {
    if (!obj || obj.value == null) return `<span style="color:var(--tv-dim)">--</span>`;
    const col = ctmColor(obj.value);
    const arrow = obj.direction === "up"
      ? ` <span style="color:#22c55e;font-weight:700;">&#8593;</span>`
      : obj.direction === "down"
        ? ` <span style="color:#f23645;font-weight:700;">&#8595;</span>`
        : "";
    return `<span style="color:${col};font-weight:600;">${Math.round(obj.value)}</span>${arrow}`;
  }

  async function ensureLoaded(force) {
    if (state.data && !force) return state.data;
    if (state.loading) return null;
    state.loading = true;
    const body = $("t20Body");
    if (body && !state.data) {
      body.innerHTML = `<tr><td colspan="12" style="padding:24px;text-align:center;color:var(--tv-muted);">Loading Top 20 21M SMA &amp; CTM scan...</td></tr>`;
    }
    try {
      const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();
      if (!state.selected) {
        state.selected = pickDefaultSelection();
      }
    } catch (err) {
      if (body) {
        body.innerHTML = `<tr><td colspan="12" style="padding:24px;text-align:center;color:var(--tv-red);">Failed to load Top 20 data (${esc(err.message)}).</td></tr>`;
      }
    } finally {
      state.loading = false;
    }
    return state.data;
  }

  function filteredRows() {
    const b = activeBucket();
    if (!b.rows) return [];
    let rows = b.rows.slice();
    if (state.filter === "zone") rows = rows.filter((r) => r.zone >= 1);
    else if (state.filter === "deploy") rows = rows.filter((r) => r.action === "DEPLOY" || r.action === "OVERRIDE");
    else if (state.filter === "mag7" && state.sheet === "stocks") rows = rows.filter((r) => r.mag7);

    const col = state.sortCol;
    const dir = state.sortDir;
    rows.sort((a, b) => {
      const val = (r) => {
        if (col === "m_ctm") return r.m_ctm && r.m_ctm.value != null ? r.m_ctm.value : 999;
        if (col === "w_ctm") return r.w_ctm && r.w_ctm.value != null ? r.w_ctm.value : 999;
        if (col === "pct_200w") return r.pct_200w != null ? r.pct_200w : 999;
        return r[col] != null ? r[col] : 999;
      };
      return (val(a) - val(b)) * dir;
    });
    return rows;
  }

  function renderPicksStrip() {
    const el = $("t20PicksStrip");
    if (!el || !state.data) return;
    const isEtf = state.sheet === "etfs";
    const b = activeBucket();
    const rowsByTk = new Map((b.rows || []).map((r) => [r.ticker, r]));
    const picks = (b.picks || []).map((tk) => rowsByTk.get(tk)).filter(Boolean);
    const watching = (b.watching || []).map((tk) => rowsByTk.get(tk)).filter(Boolean);

    const makeCard = (r, kind) => `
      <button type="button" class="t20-pick-card ${kind === "deploy" ? "deploy" : "watch"} ${state.selected === r.ticker ? "selected" : ""}" data-pick="${esc(r.ticker)}">
        <div class="t20-pick-top">
          <span class="t20-pick-tk">${esc(r.ticker)}${r.mag7 ? " &#9733;" : ""}</span>
          <span class="t20-badge ${zoneClass(r.zone)}">${esc(r.signal)} · ${esc(r.sizing)}</span>
        </div>
        <div class="t20-pick-meta">
          <span>${fmtSigned(r.pct_sma, 1)} vs 21M</span>
          <span>M-CTM ${renderCtmBadge(r.m_ctm)}</span>
          <span>W-CTM ${renderCtmBadge(r.w_ctm)}</span>
        </div>
      </button>
    `;

    let cardsHtml = "";
    if (picks.length) {
      cardsHtml += `<div class="t20-picks-label up">TONIGHT'S PICKS (${picks.length})</div>`;
      cardsHtml += `<div class="t20-picks-cards">${picks.map((r) => makeCard(r, "deploy")).join("")}</div>`;
    } else {
      cardsHtml += `<div class="t20-picks-label dim">${isEtf ? "CORE ETFS: NONE BELOW 21M SMA WITH W-CTM &#8593;" : "TONIGHT'S PICKS: NONE PASS STRICT GATE (IN ZONE + W-CTM &#8593;)"}</div>`;
    }
    if (watching.length) {
      cardsHtml += `<div class="t20-picks-label warn">IN ZONE · WAITING FOR W-CTM &#8593; (${watching.length})</div>`;
      cardsHtml += `<div class="t20-picks-cards">${watching.map((r) => makeCard(r, "watch")).join("")}</div>`;
    }
    if (!picks.length && !watching.length) {
      cardsHtml += `<div class="t20-picks-empty">${isEtf
        ? "All 7 core ETFs sit above their 21-month SMA. Diversified index ETFs normally enter zone only during broader market pullbacks; compare Weekly CTM for relative momentum cooling."
        : "All 20 mega-caps sit above their 21-month SMA. Hold cash or index default until a pullback enters zone."}</div>`;
    }

    const gen = state.data.generated_at ? state.data.generated_at.replace("T", " ").slice(0, 16) + " UTC" : "";
    if (isEtf) {
      $("t20Meta").textContent = `LSE GBP / GBX total return · ${gen} · TMPL with dividends added. Back-spliced: XWHS (IXJ), IGL5 (IGLS), VWRP (VWRL).`;
    } else {
      const skipped = state.data.skipped_short_history || [];
      const skipNote = skipped.length
        ? ` · Excluded (<21m history): ${skipped.map((s) => s.ticker).join(", ")}`
        : "";
      $("t20Meta").textContent = `${state.data.source || "Top 20"} · ${gen}${skipNote}`;
    }

    const rule1 = isEtf
      ? "Core 7 SD Desk sleeves (CSP1, CUKX, SJPA, TMPL, ATT, XWHS, IGL5) + SWDA &amp; VWRP"
      : "In global Top 20 investable market cap (drop out = sell)";

    el.innerHTML = `
      <div class="t20-rules-box">
        <div class="t20-rules-title">${isEtf ? "ETF 21M SMA Overlay" : "Decision Tree"}</div>
        <div class="t20-rule-step"><span>1</span> ${rule1}</div>
        <div class="t20-rule-step"><span>2</span> Price below 21M SMA (1x to 4x ATR zone sizing)</div>
        <div class="t20-rule-step"><span>3</span> Weekly CTM &#8593; above 6W signal = DEPLOY (&#8595; = WAIT)</div>
      </div>
      <div class="t20-picks-wrap">${cardsHtml}</div>
    `;

    el.querySelectorAll("[data-pick]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.selected = btn.dataset.pick;
        state.hoverIdx = null;
        renderTable();
        renderPicksStrip();
        renderInspector();
      });
    });
  }

  function renderTable() {
    const tbody = $("t20Body");
    if (!tbody || !state.data) return;
    const isEtf = state.sheet === "etfs";
    const b = activeBucket();
    const rows = filteredRows();
    if ($("t20Col2")) $("t20Col2").textContent = isEtf ? "ETF" : "Company";
    if ($("t20Col3")) $("t20Col3").textContent = isEtf ? "Sleeve" : "Cap";
    if ($("t20Mag7Btn")) $("t20Mag7Btn").style.display = isEtf ? "none" : "";
    $("t20Count").textContent = `${rows.length} of ${(b.rows || []).length} · ${b.counts.in_zone} in zone · ${b.counts.deploy} strict deploy`;

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="12" style="padding:20px;text-align:center;color:var(--tv-muted);">No ${isEtf ? "ETFs" : "stocks"} match the active filter.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows.map((r) => {
      const sel = state.selected === r.ticker ? " selected" : "";
      const pctCls = r.pct_sma != null && r.pct_sma < 0 ? "up" : "dim-num";
      const chgCls = r.day_chg_pct >= 0 ? "up" : "dn";
      const p200 = r.pct_200w != null ? fmtSigned(r.pct_200w, 1) : "--";
      const p200Cls = r.pct_200w != null && r.pct_200w < 0 ? "up" : "dim-num";
      const atrStr = r.atr_dist != null ? `${r.atr_dist >= 0 ? "+" : ""}${r.atr_dist.toFixed(2)}` : "--";
      const t212Tag = !isEtf && r.t212_ticker && r.t212_ticker !== r.ticker
        ? `<span class="t20-t212" title="Trading 212 ISA ticker">T212:${esc(r.t212_ticker)}</span>`
        : "";
      const spliceTag = isEtf && r.spliced_note
        ? `<span class="t20-t212" title="${esc(r.spliced_note)}">SPLICED</span>`
        : "";
      const col3Html = isEtf
        ? `<td class="num-r" style="color:var(--tv-muted);white-space:nowrap;">${esc(r.role || r.country)}</td>`
        : `<td class="num-r" style="color:var(--tv-muted)">$${Math.round(r.market_cap_bn || 0).toLocaleString("en-GB")}B</td>`;
      return `
        <tr class="t20-row${sel}" data-tk="${esc(r.ticker)}">
          <td class="num-r" style="color:var(--tv-dim)">${r.rank}</td>
          <td>
            <div class="t20-sym-cell">
              <strong style="color:var(--tv-white)">${esc(r.ticker)}</strong>
              ${r.mag7 ? `<span class="t20-star" title="Magnificent 7">&#9733;</span>` : ""}
              ${t212Tag}
              ${spliceTag}
              ${r.new_in_top20 ? `<span class="t20-new">NEW</span>` : ""}
            </div>
            <div class="t20-name-sub">${esc(r.name)}${isEtf ? "" : " · " + esc(r.country)}</div>
          </td>
          ${col3Html}
          <td class="num-r">
            <div>${fmtPx(r.price, r.currency)}</div>
            <div class="${chgCls}" style="font-size:10.5px;">${fmtSigned(r.day_chg_pct, 2)}</div>
          </td>
          <td class="num-r" style="color:var(--tv-muted)">${fmtPx(r.sma21m, r.currency)}</td>
          <td class="num-r ${pctCls}" style="font-weight:600;">${fmtSigned(r.pct_sma, 1)}</td>
          <td class="num-r" style="color:var(--tv-muted)">${atrStr}</td>
          <td><span class="t20-badge ${zoneClass(r.zone)}">${esc(r.signal)}</span> <span style="color:var(--tv-dim);font-size:11px;">${r.sizing !== "--" ? esc(r.sizing) : ""}</span></td>
          <td class="num-r">${renderCtmBadge(r.m_ctm)}</td>
          <td class="num-r">${renderCtmBadge(r.w_ctm)}</td>
          <td class="num-r ${p200Cls}">${p200}</td>
          <td><span class="t20-act ${actionClass(r.action)}">${esc(r.action)}</span></td>
        </tr>
      `;
    }).join("");

    tbody.querySelectorAll(".t20-row").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.selected = tr.dataset.tk;
        state.hoverIdx = null;
        renderTable();
        renderPicksStrip();
        renderInspector();
      });
    });

    // Update header sort indicators
    document.querySelectorAll("#t20Head th[data-sort]").forEach((th) => {
      th.classList.toggle("sort-asc", th.dataset.sort === state.sortCol && state.sortDir === 1);
      th.classList.toggle("sort-desc", th.dataset.sort === state.sortCol && state.sortDir === -1);
    });
  }

  function renderInspector() {
    const b = activeBucket();
    if (!b.rows || !b.rows.length) return;
    const r = b.rows.find((x) => x.ticker === state.selected) || b.rows[0];
    if (!r) return;

    const head = $("t20InspHead");
    const levels = $("t20InspLevels");
    const subMeta = state.sheet === "etfs"
      ? `${esc(r.name)} · ${esc(r.role || r.country)}${r.spliced_note ? " · " + esc(r.spliced_note) : ""}`
      : `${esc(r.name)} · #${r.rank} · $${Math.round(r.market_cap_bn || 0).toLocaleString("en-GB")}B`;
    head.innerHTML = `
      <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
        <strong style="color:#fff;font-size:15px;">${esc(r.ticker)}</strong>
        <span style="color:var(--tv-muted);font-size:12px;">${subMeta}</span>
        <span class="t20-badge ${zoneClass(r.zone)}">${esc(r.signal)} (${esc(r.sizing)})</span>
        <span class="t20-act ${actionClass(r.action)}">${esc(r.action)}</span>
      </div>
      <div style="display:flex;align-items:center;gap:4px;">
        <button type="button" class="tv-tool-btn ${state.ctmTf === "weekly" ? "active" : ""}" data-ctmtf="weekly">Weekly (2Y)</button>
        <button type="button" class="tv-tool-btn ${state.ctmTf === "monthly" ? "active" : ""}" data-ctmtf="monthly">Monthly (5Y)</button>
      </div>
    `;
    head.querySelectorAll("[data-ctmtf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.ctmTf = btn.dataset.ctmtf;
        state.hoverIdx = null;
        renderInspector();
      });
    });

    levels.innerHTML = `
      <div class="t20-lvl"><span>Price</span><strong>${fmtPx(r.price, r.currency)}</strong></div>
      <div class="t20-lvl"><span>21M SMA</span><strong style="color:#f59e0b">${fmtPx(r.sma21m, r.currency)}</strong></div>
      <div class="t20-lvl"><span>-1 ATR (2x)</span><strong style="color:#38bdf8">${fmtPx(r.zone1, r.currency)}</strong></div>
      <div class="t20-lvl"><span>-2 ATR (3x)</span><strong style="color:#a78bfa">${fmtPx(r.zone2, r.currency)}</strong></div>
      <div class="t20-lvl"><span>-3 ATR (4x)</span><strong style="color:#f23645">${fmtPx(r.zone3, r.currency)}</strong></div>
      <div class="t20-lvl"><span>200W SMA</span><strong>${fmtPx(r.sma200w, r.currency)}</strong></div>
    `;

    drawSyncedCharts(r);
  }

  function getActiveSeries(r) {
    return state.ctmTf === "weekly" ? r.weekly : r.monthly;
  }

  function formatAxisTick(dateStr, isWeekly) {
    if (!dateStr) return "";
    if (!isWeekly) return dateStr.slice(0, 4);
    const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    const m = parseInt(dateStr.slice(5, 7), 10) - 1;
    const yr = dateStr.slice(2, 4);
    return `${months[m] || ""} '${yr}`;
  }

  function computeXTicks(dates, isWeekly) {
    const n = dates.length;
    if (n <= 1) return [0];
    const idxs = [];
    if (!isWeekly) {
      for (let i = 0; i < n; i++) {
        if (dates[i].endsWith("-01")) idxs.push(i);
      }
      if (!idxs.length || n - 1 - idxs[idxs.length - 1] >= 6) idxs.push(n - 1);
    } else {
      // Roughly 5 evenly spaced ticks aligned across both panes
      const steps = 4;
      for (let k = 0; k <= steps; k++) {
        idxs.push(Math.round((k * (n - 1)) / steps));
      }
    }
    return idxs;
  }

  function drawSyncedCharts(r) {
    drawPriceChart(r);
    drawCtmChart(r);
  }

  function bindCrosshair(svg, r, n, W, padL, padR) {
    const pw = W - padL - padR;
    svg.onmousemove = (e) => {
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const mx = ((e.clientX - rect.left) / rect.width) * W;
      if (mx < padL || mx > W - padR) {
        if (state.hoverIdx !== null) {
          state.hoverIdx = null;
          drawSyncedCharts(r);
        }
        return;
      }
      const idx = Math.max(0, Math.min(n - 1, Math.round(((mx - padL) / pw) * (n - 1))));
      if (idx !== state.hoverIdx) {
        state.hoverIdx = idx;
        drawSyncedCharts(r);
      }
    };
    svg.onmouseleave = () => {
      if (state.hoverIdx !== null) {
        state.hoverIdx = null;
        drawSyncedCharts(r);
      }
    };
  }

  function drawPriceChart(r) {
    const svg = $("t20PriceSvg");
    const isWeekly = state.ctmTf === "weekly";
    const src = getActiveSeries(r);
    if (!svg || !src || !src.t || !src.t.length) return;
    const W = 540, H = 220;
    const pad = { l: 54, r: 14, t: 20, b: 22 };
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;
    const n = src.t.length;
    const xOf = (i) => pad.l + (i / Math.max(1, n - 1)) * pw;

    const smaArr = src.sma || [];
    const z1Arr = src.z1 || [];
    const z2Arr = src.z2 || [];
    const z3Arr = src.z3 || [];

    const vals = [];
    for (let i = 0; i < n; i++) {
      if (src.c[i] != null) vals.push(src.c[i]);
      if (smaArr[i] != null) vals.push(smaArr[i]);
      if (z2Arr[i] != null) vals.push(z2Arr[i]);
    }
    const yMin = Math.min(...vals) * 0.94;
    const yMax = Math.max(...vals) * 1.05;
    const yOf = (v) => pad.t + ph - ((v - yMin) / Math.max(1e-6, yMax - yMin)) * ph;

    const linePath = (arr) => {
      let d = "";
      for (let i = 0; i < n; i++) {
        if (arr[i] == null) continue;
        d += `${d ? "L" : "M"}${xOf(i).toFixed(1)},${yOf(arr[i]).toFixed(1)} `;
      }
      return d;
    };

    const bandPath = (topArr, botArr) => {
      const top = [], bot = [];
      for (let i = 0; i < n; i++) {
        if (topArr[i] != null && botArr[i] != null) {
          top.push(`${xOf(i).toFixed(1)},${yOf(topArr[i]).toFixed(1)}`);
          bot.unshift(`${xOf(i).toFixed(1)},${yOf(botArr[i]).toFixed(1)}`);
        }
      }
      if (top.length < 2) return "";
      return `M${top.join(" L")} L${bot.join(" L")} Z`;
    };

    let out = [];
    for (let k = 0; k <= 4; k++) {
      const v = yMin + ((yMax - yMin) * k) / 4;
      const y = yOf(v);
      out.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="#262a34" stroke-width="1" />`);
      out.push(`<text x="${pad.l - 6}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" fill="#8c8c8c" font-size="10.5">${v >= 1000 ? Math.round(v).toLocaleString("en-GB") : v >= 100 ? v.toFixed(0) : v.toFixed(1)}</text>`);
    }

    const xTicks = computeXTicks(src.t, isWeekly);
    xTicks.forEach((i) => {
      const x = xOf(i);
      out.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${H - pad.b}" stroke="#1f232c" stroke-width="1" />`);
      out.push(`<text x="${x.toFixed(1)}" y="${H - 5}" text-anchor="middle" fill="#707070" font-size="10">${formatAxisTick(src.t[i], isWeekly)}</text>`);
    });

    const pZ1 = bandPath(smaArr, z1Arr);
    const pZ2 = bandPath(z1Arr, z2Arr);
    const pZ3 = bandPath(z2Arr, z3Arr);
    if (pZ1) out.push(`<path d="${pZ1}" fill="#22c55e" opacity="0.10" />`);
    if (pZ2) out.push(`<path d="${pZ2}" fill="#3b82f6" opacity="0.11" />`);
    if (pZ3) out.push(`<path d="${pZ3}" fill="#a855f7" opacity="0.11" />`);

    out.push(`<path d="${linePath(z1Arr)}" fill="none" stroke="#38bdf8" stroke-width="1" stroke-dasharray="3,3" opacity="0.65" />`);
    out.push(`<path d="${linePath(z2Arr)}" fill="none" stroke="#a78bfa" stroke-width="1" stroke-dasharray="3,3" opacity="0.55" />`);
    out.push(`<path d="${linePath(smaArr)}" fill="none" stroke="#f59e0b" stroke-width="1.8" />`);
    // The newest week or month is "in flight" until its period closes: dashed segment, hollow point.
    const inFlight = n >= 2 && window.SDMath.barInFlight(src.t[n - 1], src.t[n - 2]);
    if (inFlight && src.c[n - 1] != null && src.c[n - 2] != null) {
      out.push(`<path d="${linePath(src.c.slice(0, n - 1))}" fill="none" stroke="#ffffff" stroke-width="2" />`);
      out.push(`<line x1="${xOf(n - 2).toFixed(1)}" y1="${yOf(src.c[n - 2]).toFixed(1)}" x2="${xOf(n - 1).toFixed(1)}" y2="${yOf(src.c[n - 1]).toFixed(1)}" stroke="#ffffff" stroke-width="2" stroke-dasharray="3,3" opacity="0.8" />`);
    } else {
      out.push(`<path d="${linePath(src.c)}" fill="none" stroke="#ffffff" stroke-width="2" />`);
    }

    const hi = state.hoverIdx != null && state.hoverIdx < n ? state.hoverIdx : null;
    const activeI = hi != null ? hi : n - 1;
    const pxVal = src.c[activeI];
    const smaVal = smaArr[activeI];
    const pctVal = pxVal != null && smaVal != null && smaVal > 0 ? ((pxVal - smaVal) / smaVal) * 100 : null;

    if (hi != null) {
      const hx = xOf(hi);
      out.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${H - pad.b}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="2,2" opacity="0.75" />`);
      if (pxVal != null) {
        out.push(`<circle cx="${hx.toFixed(1)}" cy="${yOf(pxVal).toFixed(1)}" r="4" fill="#ffffff" stroke="#000" stroke-width="1.2" />`);
      }
      if (smaVal != null) {
        out.push(`<circle cx="${hx.toFixed(1)}" cy="${yOf(smaVal).toFixed(1)}" r="3.2" fill="#f59e0b" stroke="#000" stroke-width="1" />`);
      }
    } else if (pxVal != null) {
      const belowSma = smaVal != null && pxVal < smaVal;
      const dotCol = belowSma ? "#22c55e" : "#ffffff";
      out.push(inFlight
        ? `<circle cx="${xOf(n - 1).toFixed(1)}" cy="${yOf(pxVal).toFixed(1)}" r="3.5" fill="#000000" stroke="${dotCol}" stroke-width="1.6" />`
        : `<circle cx="${xOf(n - 1).toFixed(1)}" cy="${yOf(pxVal).toFixed(1)}" r="3.5" fill="${dotCol}" stroke="#000" stroke-width="1" />`);
    }

    const tfLabel = isWeekly ? "Weekly Close (2Y)" : "Monthly Close (5Y)";
    const flightTxt = inFlight ? ` · latest ${isWeekly ? "week" : "month"} in flight` : "";
    const hdrTxt = hi != null
      ? `${src.t[hi]}${inFlight && hi === n - 1 ? " (in flight)" : ""} · ${inFlight && hi === n - 1 ? "Price" : "Close"} ${fmtPx(pxVal, r.currency)} · 21M SMA ${fmtPx(smaVal, r.currency)} (${fmtSigned(pctVal, 1)})`
      : `${tfLabel} (white) · 21M SMA (amber) · -1/-2/-3 ATR Zones${flightTxt}`;
    out.push(`<text x="${pad.l + 4}" y="${pad.t - 6}" fill="${hi != null ? "#ffffff" : "#8c8c8c"}" font-size="10.5" font-weight="${hi != null ? "600" : "400"}">${hdrTxt}</text>`);

    svg.innerHTML = out.join("");
    bindCrosshair(svg, r, n, W, pad.l, pad.r);
  }

  function drawCtmChart(r) {
    const svg = $("t20CtmSvg");
    if (!svg) return;
    const isWeekly = state.ctmTf === "weekly";
    const src = getActiveSeries(r);
    const W = 540, H = 165;
    if (!src || !src.t || !src.t.length || !src.ctm.some((v) => v != null)) {
      svg.innerHTML = `
        <rect x="0" y="0" width="${W}" height="${H}" fill="#000000" />
        <text x="${W / 2}" y="${H / 2 - 4}" text-anchor="middle" fill="#8c8c8c" font-size="12">Chande Trend Meter warming up</text>
      `;
      return;
    }
    const pad = { l: 54, r: 14, t: 20, b: 22 };
    const pw = W - pad.l - pad.r;
    const ph = H - pad.t - pad.b;
    const n = src.t.length;
    const xOf = (i) => pad.l + (i / Math.max(1, n - 1)) * pw;
    const yOf = (v) => pad.t + ph - (Math.max(0, Math.min(100, v)) / 100) * ph;

    let out = [];
    out.push(`<rect x="${pad.l}" y="${yOf(100).toFixed(1)}" width="${pw}" height="${(yOf(80) - yOf(100)).toFixed(1)}" fill="#089981" opacity="0.11" />`);
    out.push(`<rect x="${pad.l}" y="${yOf(60).toFixed(1)}" width="${pw}" height="${(yOf(20) - yOf(60)).toFixed(1)}" fill="#f59e0b" opacity="0.06" />`);
    out.push(`<rect x="${pad.l}" y="${yOf(20).toFixed(1)}" width="${pw}" height="${(yOf(0) - yOf(20)).toFixed(1)}" fill="#f23645" opacity="0.12" />`);

    [0, 20, 60, 80, 100].forEach((v) => {
      const y = yOf(v);
      out.push(`<line x1="${pad.l}" y1="${y.toFixed(1)}" x2="${W - pad.r}" y2="${y.toFixed(1)}" stroke="#262a34" stroke-width="1" stroke-dasharray="${v === 20 || v === 60 || v === 80 ? "2,3" : ""}" />`);
      out.push(`<text x="${pad.l - 6}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" fill="#8c8c8c" font-size="10">${v}</text>`);
    });

    const xTicks = computeXTicks(src.t, isWeekly);
    xTicks.forEach((i) => {
      const x = xOf(i);
      out.push(`<line x1="${x.toFixed(1)}" y1="${pad.t}" x2="${x.toFixed(1)}" y2="${H - pad.b}" stroke="#1f232c" stroke-width="1" />`);
      out.push(`<text x="${x.toFixed(1)}" y="${H - 5}" text-anchor="middle" fill="#707070" font-size="10">${formatAxisTick(src.t[i], isWeekly)}</text>`);
    });

    const linePath = (arr) => {
      let d = "";
      for (let i = 0; i < n; i++) {
        if (arr[i] == null) continue;
        d += `${d ? "L" : "M"}${xOf(i).toFixed(1)},${yOf(arr[i]).toFixed(1)} `;
      }
      return d;
    };

    out.push(`<path d="${linePath(src.sig)}" fill="none" stroke="#f59e0b" stroke-width="1.3" stroke-dasharray="3,2" opacity="0.85" />`);
    out.push(`<path d="${linePath(src.ctm)}" fill="none" stroke="#38bdf8" stroke-width="2" />`);

    const hi = state.hoverIdx != null && state.hoverIdx < n ? state.hoverIdx : null;
    const activeI = hi != null ? hi : n - 1;
    const cVal = src.ctm[activeI];
    const sVal = src.sig[activeI];
    const dirArrow = cVal != null && sVal != null ? (cVal > sVal + 0.1 ? "↑" : cVal < sVal - 0.1 ? "↓" : "→") : "";

    if (hi != null) {
      const hx = xOf(hi);
      out.push(`<line x1="${hx.toFixed(1)}" y1="${pad.t}" x2="${hx.toFixed(1)}" y2="${H - pad.b}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="2,2" opacity="0.75" />`);
      if (cVal != null) {
        out.push(`<circle cx="${hx.toFixed(1)}" cy="${yOf(cVal).toFixed(1)}" r="4" fill="${ctmColor(cVal)}" stroke="#000" stroke-width="1.2" />`);
      }
    } else if (cVal != null) {
      out.push(`<circle cx="${xOf(n - 1).toFixed(1)}" cy="${yOf(cVal).toFixed(1)}" r="3.5" fill="${ctmColor(cVal)}" stroke="#000" stroke-width="1" />`);
    }

    const label = isWeekly ? "Weekly CTM (tactical gate)" : "Monthly CTM (strategic regime)";
    const statusTxt = cVal != null
      ? `${cVal.toFixed(0)} ${dirArrow} vs sig ${sVal != null ? sVal.toFixed(0) : "--"}`
      : "No reading";
    out.push(`<text x="${pad.l + 4}" y="${pad.t - 6}" fill="#dbdbdb" font-size="10.5" font-weight="600">${hi != null ? src.t[hi] + " · " : ""}${label}: ${statusTxt}</text>`);

    svg.innerHTML = out.join("");
    bindCrosshair(svg, r, n, W, pad.l, pad.r);
  }

  function switchSheet(sheetName) {
    state.sheet = sheetName === "etfs" ? "etfs" : "stocks";
    if (state.sheet === "etfs" && state.filter === "mag7") {
      state.filter = "all";
      document.querySelectorAll("[data-t20-filter]").forEach((b) => b.classList.toggle("active", b.dataset.t20Filter === "all"));
    }
    state.sortCol = "rank";
    state.sortDir = 1;
    state.hoverIdx = null;
    state.selected = pickDefaultSelection();
    document.querySelectorAll("[data-t20-sheet]").forEach((b) => b.classList.toggle("active", b.dataset.t20Sheet === state.sheet));
    if (state.data) {
      renderPicksStrip();
      renderTable();
      renderInspector();
    }
  }

  function bind() {
    if (state.bound) return;
    state.bound = true;

    document.querySelectorAll("[data-t20-sheet]").forEach((btn) => {
      btn.addEventListener("click", () => switchSheet(btn.dataset.t20Sheet));
    });

    document.querySelectorAll("[data-t20-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.filter = btn.dataset.t20Filter;
        document.querySelectorAll("[data-t20-filter]").forEach((b) => b.classList.toggle("active", b === btn));
        renderTable();
      });
    });

    document.querySelectorAll("#t20Head th[data-sort]").forEach((th) => {
      th.addEventListener("click", () => {
        const col = th.dataset.sort;
        if (state.sortCol === col) state.sortDir *= -1;
        else {
          state.sortCol = col;
          state.sortDir = col === "market_cap_bn" || col === "atr_dist" ? -1 : 1;
        }
        renderTable();
      });
    });
  }

  async function activate(force, sheetArg) {
    bind();
    if (sheetArg === "etfs" || sheetArg === "stocks") {
      state.sheet = sheetArg;
      document.querySelectorAll("[data-t20-sheet]").forEach((b) => b.classList.toggle("active", b.dataset.t20Sheet === state.sheet));
    }
    await ensureLoaded(Boolean(force));
    if (!state.data) return;
    if (!activeBucket().rows.some((r) => r.ticker === state.selected)) {
      state.selected = pickDefaultSelection();
    }
    renderPicksStrip();
    renderTable();
    renderInspector();
  }

  root.SDTop20 = { bind, activate, switchSheet };
})(window);
