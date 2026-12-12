/* Valuation view: each sleeve's P/E (or the gilt yield) against its own history, in standard deviations.
   Data: data/valuation.json, written by fetch_valuation.py in the weekday Global radar run.
   Negative z means cheaper than average. For gilts the sign is flipped, because a high yield is a cheap price. */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const ORDER = ["US", "UK", "JP", "EM", "F250", "GILT"];
  const BL = [["2006", "Since 2006"], ["all", "Full history"], ["10y", "10 years"], ["5y", "5 years"]];
  const MIN_Z = 36; // months of history before a z-score is shown
  const MN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const st = { sc: "z", av: "2006", rg: "2006", on: Object.fromEntries(ORDER.map((k) => [k, true])), wired: false, loading: null };
  let DOC = null;
  let S = {};
  let geo = null;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const f1 = (v) => (v == null ? "·" : v.toFixed(1));
  const f2 = (v) => (v == null ? "·" : v.toFixed(2));
  const zf = (v) => {
    if (v == null) return "·";
    const a = Math.abs(v).toFixed(1);
    return a === "0.0" ? "0.0" : (v > 0 ? "+" : "−") + a;
  };
  const col = (k) => getComputedStyle($("view-valuation")).getPropertyValue("--vl-" + k).trim() || "#888";
  const ymLab = (ym) => MN[+ym.slice(5, 7) - 1] + " " + ym.slice(0, 4);
  const dLab = (d) => +d.slice(8, 10) + " " + MN[+d.slice(5, 7) - 1] + " " + d.slice(0, 4);
  const yfM = (ym) => +ym.slice(0, 4) + (+ym.slice(5, 7) - 0.5) / 12;
  const yfD = (d) => +d.slice(0, 4) + (+d.slice(5, 7) - 1 + +d.slice(8, 10) / 31) / 12;
  function ymAdd(ym, k) {
    const m = +ym.slice(0, 4) * 12 + +ym.slice(5, 7) - 1 + k;
    return Math.floor(m / 12) + "-" + String((m % 12) + 1).padStart(2, "0");
  }
  const blName = (b) => BL.find((x) => x[0] === b)[1].toLowerCase();
  const unit = (k) => (k === "GILT" ? "%" : "");
  const word = (z) => (z == null ? "" : Math.abs(z) < 0.25 ? "near average" : z < 0 ? "cheaper than usual" : "dearer than usual");
  const tone = (z) => (z == null ? "vl-flat" : Math.abs(z) < 0.25 ? "vl-flat" : z < 0 ? "vl-cheap" : "vl-dear");

  function prepare(doc) {
    S = {};
    for (const k of ORDER) {
      const s = doc.series[k];
      if (!s) continue;
      let pts;
      if (k === "F250") {
        const byM = {};
        for (const [d, v] of s.daily || []) byM[d.slice(0, 7)] = v;
        pts = Object.keys(byM).sort().map((m) => [m, byM[m]]);
      } else {
        pts = s.monthly || [];
      }
      const lastPt = pts[pts.length - 1];
      let latest = lastPt ? { v: lastPt[1], when: ymLab(lastPt[0]), x: yfM(lastPt[0]), est: false } : null;
      if (s.est && lastPt && s.est.from_month === lastPt[0]) {
        latest = { v: s.est.value, when: dLab(s.est.date), x: yfD(s.est.date), est: true, move: s.est.move_pct, idx: s.est.index, from: ymLab(s.est.from_month) };
      } else if (k === "GILT" && s.latest) {
        latest = { v: s.latest.nominal, when: dLab(s.latest.date), x: yfD(s.latest.date), est: false };
      } else if (k === "F250" && s.daily && s.daily.length) {
        const d = s.daily[s.daily.length - 1];
        latest = { v: d[1], when: dLab(d[0]), x: yfD(d[0]), est: false };
      }
      S[k] = { ...s, k, pts, map: Object.fromEntries(pts), latest, sign: s.sense === "yield" ? -1 : 1, ok: pts.length >= MIN_Z, memo: {} };
    }
  }

  function base(k, b) {
    const s = S[k];
    if (!s.ok) return null;
    if (s.memo[b] !== undefined) return s.memo[b];
    const end = s.pts[s.pts.length - 1][0];
    const cut = b === "10y" ? ymAdd(end, -120) : b === "5y" ? ymAdd(end, -60) : null;
    const v = s.pts.filter(([m]) => (b === "all" ? true : b === "2006" ? m >= "2006-01" : m > cut)).map((p) => p[1]);
    if (v.length < 24) return (s.memo[b] = null);
    const mean = v.reduce((a, c) => a + c, 0) / v.length;
    const sd = Math.sqrt(v.reduce((a, c) => a + (c - mean) ** 2, 0) / v.length);
    return (s.memo[b] = { mean, sd, n: v.length });
  }
  function zOf(k, v, b) {
    const bs = base(k, b || st.av);
    return bs && v != null ? (S[k].sign * (v - bs.mean)) / bs.sd : null;
  }

  /* ---------- cards ---------- */
  function cards() {
    const b = st.av;
    $("vlCards").innerHTML = ORDER.filter((k) => S[k]).map((k) => {
      const s = S[k], L = s.latest, bs = base(k, b), z = L ? zOf(k, L.v) : null;
      const val = k === "GILT" ? "Yield" : s.measure.replace(" (bottom-up)", "");
      let extra = "";
      if (k === "US" && DOC.fed_through) extra = `<div class="vl-row"><span>Fed data to ${esc(ymLab(DOC.fed_through))}, Siblis x ${DOC.us_scale ? DOC.us_scale.ratio.toFixed(3) : "1"} after</span></div>`;
      if (k === "EM") {
        const fl = s.forward_latest, cp = s.cape && s.cape.length ? s.cape[s.cape.length - 1] : null;
        extra = `<div class="vl-row">${fl ? `<span>Forward <b>${f2(fl.value)}</b></span>` : ""}${cp ? `<span>CAPE <b>${f1(cp[1])}</b></span>` : ""}</div>`;
      }
      if (k === "F250") {
        const first = s.daily && s.daily.length ? s.daily[0][0] : null;
        const chk = s.check_f100 && s.check_f100.length ? s.check_f100[s.check_f100.length - 1][1] : null;
        const cv = s.coverage;
        extra = `<div class="vl-row">${chk != null ? `<span>FTSE 100, same method <b>${f1(chk)}</b></span>` : ""}${cv ? `<span>${cv.n} of ${cv.of} shares, ${Math.round(cv.cap_cover)}% of value</span>` : ""}</div>` +
          (!s.ok && first ? `<div class="vl-row"><span>Logged daily from ${esc(dLab(first))}. SD score from ${esc(ymLab(ymAdd(first.slice(0, 7), MIN_Z)))}.</span></div>` : "");
      }
      if (k === "GILT" && s.real && s.real.length) extra = `<div class="vl-row"><span>Real yield <b>${f2(s.real[s.real.length - 1][1])}%</b></span><span>${s.real[s.real.length - 1][0] ? esc(ymLab(s.real[s.real.length - 1][0])) : ""}</span></div>`;
      const zHtml = z == null ? `<div class="vl-z vl-flat">·<small>no SD score yet</small></div>` : `<div class="vl-z">${zf(z)}<small class="${tone(z)}">${word(z)}</small></div>`;
      return `<div class="vl-kpi" style="--c:var(--vl-${k})">
        <h3>${esc(s.name)}<span>${esc(s.sleeve)}</span></h3>${zHtml}
        <div class="vl-row"><span>${esc(val)} <b>${L ? (k === "GILT" ? f2(L.v) : f1(L.v)) + unit(k) : "·"}</b></span>${bs ? `<span>Avg <b>${k === "GILT" ? f2(bs.mean) : f1(bs.mean)}${unit(k)}</b></span><span>SD <b>${f1(bs.sd)}</b></span>` : ""}</div>
        <div class="vl-row"><span>${L ? esc(L.when) : ""}</span>${L && L.est ? `<span class="vl-est" title="${esc(s.name)} P/E at ${esc(L.from)} month-end x ${esc(L.idx)} move since (${L.move >= 0 ? "+" : ""}${L.move.toFixed(1)}%)">EST.</span>` : ""}</div>${extra}
      </div>`;
    }).join("");
  }

  /* ---------- tables ---------- */
  function tables() {
    const b = st.av;
    $("vlZtbl").innerHTML = `<thead><tr><th>Sleeve</th>${BL.map(([v, t]) => `<th class="${v === b ? "sel" : ""}">${t}</th>`).join("")}</tr></thead><tbody>${ORDER.filter((k) => S[k]).map((k) => `<tr><td><span style="color:var(--vl-${k})">●</span> ${esc(S[k].name)}</td>${BL.map(([v]) => {
      const z = S[k].latest ? zOf(k, S[k].latest.v, v) : null;
      return `<td class="${v === b ? "sel " : ""}${tone(z)}">${zf(z)}</td>`;
    }).join("")}</tr>`).join("")}</tbody>`;

    const g = S.GILT;
    const gy = g && g.latest ? g.latest.v : null;
    const rows = ["US", "UK", "JP", "EM", "F250"].filter((k) => S[k] && S[k].latest).map((k) => {
      const s = S[k], pe = s.latest.v, ey = 100 / pe, gap = gy == null ? null : ey - gy;
      let avg = null;
      if (g) {
        const v = s.pts.filter(([m]) => m >= "2006-01" && g.map[m] != null).map(([m, p]) => 100 / p - g.map[m]);
        if (v.length >= MIN_Z) avg = v.reduce((a, c) => a + c, 0) / v.length;
      }
      const d = gap != null && avg != null ? gap - avg : null;
      return `<tr><td><span style="color:var(--vl-${k})">●</span> ${esc(s.name)}${k === "EM" ? " <span class='m'>(trailing)</span>" : ""}</td><td>${f1(pe)}</td><td>${f1(ey)}%</td><td>${f1(gap)}</td><td>${f1(avg)}</td><td class="${d == null ? "vl-flat" : d < -0.25 ? "vl-dear" : d > 0.25 ? "vl-cheap" : "vl-flat"}">${d == null ? "·" : (d >= 0 ? "+" : "−") + Math.abs(d).toFixed(1)}</td></tr>`;
    }).join("");
    $("vlGap").innerHTML = `<thead><tr><th>Market</th><th>P/E</th><th>Earnings yield</th><th>Gap now (pts)</th><th>Avg gap since 2006</th><th>Now vs avg</th></tr></thead><tbody>${rows}</tbody>` +
      (gy != null ? `<tfoot><tr><td colspan="6" class="m">5-year gilt yield ${f2(gy)}% (${esc(g.latest.when)})</td></tr></tfoot>` : "");
  }

  function sources() {
    const stt = DOC.status || {};
    const line = (key, label) => {
      const x = stt[key];
      if (!x) return "";
      return `<li><b>${label}</b>: ${x.ok ? "ok" : `<span class="vl-bad">failed (${esc(x.error)})</span>`}${x.through ? `, data to ${esc(ymLab(x.through))}` : ""}</li>`;
    };
    $("vlSrc").innerHTML = `<div class="vl-h">Sources and method</div>
      <ul>
        <li><b>S&amp;P 500 forward P/E</b>: Fed Financial Stability Report fig 1.4 (LSEG I/B/E/S) to ${esc(ymLab(DOC.fed_through))}, with the 1988 to 1989 values from a 2018 Fed speech. Later months use the Siblis "U.S. Large Cap" forward P/E, scaled to the Fed level by its ratio a year earlier.</li>
        <li><b>FTSE 100 and Nikkei 225 forward P/E</b>: Siblis Research month-end, read off its free chart for 2006 to 2025 (average error 0.05 and 0.12 against Siblis's year-end table), then its printed monthly values.</li>
        <li><b>Emerging markets</b>: Siblis EM index (1,000 largest EM companies, not MSCI EM). The SD score uses trailing P/E from 1990, because Siblis gives no free forward history. Its forward P/E is shown for the latest month only.</li>
        <li><b>FTSE 250 ex trusts</b>: forward P/E summed from Yahoo forward EPS for each share (sum of market values / sum of forward earnings, in the same currency). Investment trusts have no forecasts and drop out. Yahoo uses next fiscal year EPS, so its level runs above Siblis: the FTSE 100 on the same method is shown for comparison. The SD score starts after 3 years of daily logging.</li>
        <li><b>Gilts</b>: Bank of England 5-year nominal zero coupon yield from 1982, real yield = nominal minus implied inflation from 1985. The SD score is flipped so negative means cheap (a high yield).</li>
        <li><b>Updates</b>: weekday Global radar run after the US close. Siblis posts month-end figures around the 10th. Between those, each P/E shows an estimate (EST.): last month-end P/E x the index move since then. The Fed table updates twice a year and is loaded by hand.</li>
      </ul>
      <ul>${line("siblis_country", "Siblis country table")}${line("siblis_em", "Siblis EM page")}${line("boe", "Bank of England yields")}${line("index_moves", "Index prices for estimates")}${line("f250", "FTSE 250 bottom-up")}${line("f100_check", "FTSE 100 bottom-up check")}</ul>`;
  }

  /* ---------- chart ---------- */
  function draw() {
    const svg = $("vlChart");
    if (!svg || !DOC) return;
    const W = svg.clientWidth, H = svg.clientHeight;
    if (!W) return;
    const z = st.sc === "z";
    const narrow = W < 620;
    const m = { l: z ? 40 : 34, r: narrow ? 64 : 150, t: 12, b: 26 };
    const keys = ORDER.filter((k) => S[k] && st.on[k] && S[k].ok && (z || k !== "GILT"));
    const end = Math.max(...ORDER.filter((k) => S[k] && S[k].latest).map((k) => S[k].latest.x)) + 0.02;
    const first = keys.length ? Math.min(...keys.map((k) => yfM(S[k].pts[0][0]))) : 2006;
    const x0 = st.rg === "all" ? Math.floor(first) : st.rg === "2006" ? 2006 : Math.floor(end - 10);
    const val = (k, v) => (z ? zOf(k, v) : v);
    const vis = (k) => S[k].pts.filter(([d]) => yfM(d) >= x0);
    let lo = z ? -2.5 : Infinity, hi = z ? 2.5 : -Infinity;
    for (const k of keys) {
      for (const [, v] of vis(k)) { const y = val(k, v); if (y == null) continue; lo = Math.min(lo, y); hi = Math.max(hi, y); }
      if (!z) { const a = base(k, st.av); if (a) { lo = Math.min(lo, a.mean); hi = Math.max(hi, a.mean); } }
    }
    if (!isFinite(lo)) { lo = 8; hi = 20; }
    lo = z ? Math.floor(lo * 2) / 2 : Math.max(0, Math.floor(lo - 1));
    hi = z ? Math.ceil(hi * 2) / 2 : Math.ceil(hi + 1);
    const X = (t) => m.l + ((t - x0) / (end - x0)) * (W - m.l - m.r);
    const Y = (v) => m.t + ((hi - v) / (hi - lo)) * (H - m.t - m.b);
    let s = "";
    if (z) s += `<rect x="${m.l}" width="${W - m.l - m.r}" y="${Y(1)}" height="${Y(-1) - Y(1)}" fill="rgba(255,255,255,0.04)"/>`;
    const ys = z ? (hi - lo > 8 ? 2 : 1) : hi - lo > 24 ? 5 : hi - lo > 12 ? 2 : 1;
    for (let v = Math.ceil(lo / ys) * ys; v <= hi + 1e-9; v += ys) {
      s += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(v)}" y2="${Y(v)}" stroke="${z && v === 0 ? "#5a5a5a" : "#1c1c1c"}"/>`;
      s += `<text x="${m.l - 6}" y="${Y(v) + 4}" text-anchor="end">${z ? (v > 0 ? "+" + v : v === 0 ? "avg" : "−" + -v) : v}</text>`;
    }
    const px = (W - m.l - m.r) / (end - x0);
    const step = [1, 2, 4, 5, 10].find((n) => n * px >= 56) || 10;
    for (let y = Math.ceil(x0 / step) * step; y <= end; y += step) s += `<text x="${X(y)}" y="${H - 7}" text-anchor="middle">${y}</text>`;
    const ends = [];
    for (const k of keys) {
      const c = col(k), p = vis(k), a = base(k, st.av), L = S[k].latest;
      if (!p.length) continue;
      if (!z && a) s += `<line x1="${m.l}" x2="${W - m.r}" y1="${Y(a.mean)}" y2="${Y(a.mean)}" stroke="${c}" stroke-width="1.2" stroke-dasharray="6 5" opacity=".7"/>`;
      let path = "", prev = null;
      for (const [d, v] of p) {
        const y = val(k, v);
        if (y == null) continue;
        const t = yfM(d);
        path += (prev !== null && t - prev > 0.1 ? "M" : path ? "L" : "M") + X(t).toFixed(1) + "," + Y(y).toFixed(1);
        prev = t;
      }
      s += `<path d="${path}" fill="none" stroke="${c}" stroke-width="1.8" stroke-linejoin="round"/>`;
      const [ld, lv] = p[p.length - 1];
      const ly = val(k, L.v);
      if (L.x > yfM(ld) + 0.01) s += `<line x1="${X(yfM(ld))}" y1="${Y(val(k, lv))}" x2="${X(L.x)}" y2="${Y(ly)}" stroke="${c}" stroke-width="1.6" stroke-dasharray="3 3"/>`;
      s += `<circle cx="${X(L.x)}" cy="${Y(ly)}" r="3.5" fill="${L.est ? "#000" : c}" stroke="${c}" stroke-width="1.6"/>`;
      ends.push({ y: Y(ly), c, t: `${narrow ? S[k].sleeve : S[k].name} ${z ? zf(ly) : f1(L.v)}`, sub: z ? `${k === "GILT" ? "yield " + f2(L.v) + "%" : "P/E " + f1(L.v)}${L.est ? " est." : ""}` : `avg ${a ? f1(a.mean) : "·"}` });
    }
    ends.sort((a, b) => a.y - b.y);
    for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 28) ends[i].y = ends[i - 1].y + 28;
    for (const e of ends) s += `<text x="${W - m.r + 9}" y="${e.y + 1}" style="fill:${e.c};font-weight:600">${esc(e.t)}</text><text x="${W - m.r + 9}" y="${e.y + 14}">${esc(e.sub)}</text>`;
    s += `<line id="vlCross" y1="${m.t}" y2="${H - m.b}" stroke="#5a5a5a" stroke-dasharray="3 3" visibility="hidden"/><rect id="vlHit" x="${m.l}" y="${m.t}" width="${W - m.l - m.r}" height="${H - m.t - m.b}" fill="transparent"/>`;
    svg.innerHTML = s;
    geo = { X, x0, end, m, W, keys };
    const hit = svg.querySelector("#vlHit");
    hit.addEventListener("pointermove", hover);
    hit.addEventListener("pointerleave", () => { $("vlTip").style.display = "none"; svg.querySelector("#vlCross").setAttribute("visibility", "hidden"); });
  }

  function hover(e) {
    const svg = $("vlChart"), r = svg.getBoundingClientRect(), g = geo, x = e.clientX - r.left;
    const t = g.x0 + ((x - g.m.l) / (g.W - g.m.l - g.m.r)) * (g.end - g.x0);
    const yy = Math.floor(t), mm = Math.min(11, Math.max(0, Math.floor((t - yy) * 12)));
    const key = `${yy}-${String(mm + 1).padStart(2, "0")}`;
    const rows = g.keys.map((k) => {
      const v = S[k].map[key];
      if (v == null) return "";
      return `<div><b style="color:${col(k)}">${esc(S[k].name)}</b> ${k === "GILT" ? f2(v) + "%" : f1(v)} <span class="m">(${zf(zOf(k, v))} sd)</span></div>`;
    }).join("");
    const cross = svg.querySelector("#vlCross"), cx = g.X(yy + (mm + 0.5) / 12);
    cross.setAttribute("x1", cx); cross.setAttribute("x2", cx); cross.setAttribute("visibility", rows ? "visible" : "hidden");
    const tip = $("vlTip");
    if (!rows) { tip.style.display = "none"; return; }
    tip.innerHTML = `<div class="m">${MN[mm]} ${yy}</div>${rows}`;
    tip.style.display = "block";
    const tw = tip.offsetWidth;
    tip.style.left = (cx + 14 + tw > r.width ? cx - 14 - tw : cx + 14) + "px";
    tip.style.top = Math.max(0, e.clientY - r.top - 40) + "px";
  }

  function chips() {
    $("vlChips").innerHTML = ORDER.filter((k) => S[k]).map((k) => {
      const dis = !S[k].ok || (st.sc !== "z" && k === "GILT");
      return `<button class="vl-chip${st.on[k] && !dis ? " on" : ""}" data-vl-k="${k}" style="--c:var(--vl-${k})"${dis ? " disabled" : ""} title="${dis ? (S[k].ok ? "Yields are on a different scale: switch to SD" : "Not enough history yet") : "Show or hide"}"><i></i>${esc(S[k].name)}</button>`;
    }).join("");
    $("vlChips").querySelectorAll("[data-vl-k]").forEach((b) => b.addEventListener("click", () => { st.on[b.dataset.vlK] = !st.on[b.dataset.vlK]; chips(); draw(); }));
  }

  function render() {
    if (!DOC) return;
    cards(); tables(); sources(); chips(); draw();
    document.querySelectorAll("[data-vl-sc]").forEach((b) => b.classList.toggle("active", b.dataset.vlSc === st.sc));
    document.querySelectorAll("[data-vl-av]").forEach((b) => b.classList.toggle("active", b.dataset.vlAv === st.av));
    document.querySelectorAll("[data-vl-rg]").forEach((b) => b.classList.toggle("active", b.dataset.vlRg === st.rg));
    $("vlNote").textContent = st.sc === "z"
      ? `SD score = (value minus its average ${blName(st.av)}) / its standard deviation over the same window. Negative means cheaper than usual. Gilts are flipped: a high yield is a cheap price. The grey band is within 1 SD of average.`
      : `Raw P/E. Dashed lines are each market's average ${blName(st.av)}. Gilts drop out of this chart because yields use a different scale.`;
  }

  function wire() {
    if (st.wired) return;
    st.wired = true;
    document.querySelectorAll("[data-vl-sc]").forEach((b) => b.addEventListener("click", () => { st.sc = b.dataset.vlSc; render(); }));
    document.querySelectorAll("[data-vl-av]").forEach((b) => b.addEventListener("click", () => { st.av = b.dataset.vlAv; render(); }));
    document.querySelectorAll("[data-vl-rg]").forEach((b) => b.addEventListener("click", () => { st.rg = b.dataset.vlRg; render(); }));
    new ResizeObserver(() => draw()).observe($("vlChart"));
  }

  function activate() {
    wire();
    if (DOC) { render(); return; }
    if (st.loading) return;
    $("vlAsof").textContent = "Loading...";
    st.loading = fetch("./data/valuation.json", { cache: "no-cache" })
      .then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then((doc) => {
        DOC = doc;
        prepare(doc);
        const sib = doc.status && doc.status.siblis_country && doc.status.siblis_country.through;
        $("vlAsof").textContent = `Updated ${doc.updated.slice(0, 10)}${sib ? " · month-end data to " + ymLab(sib) : ""}`;
        render();
      })
      .catch((e) => { $("vlAsof").textContent = "Valuation data did not load (" + e.message + ")"; st.loading = null; });
  }

  window.SDValuation = { activate };
})();
