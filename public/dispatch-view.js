/* SD Desk Macro Dispatch reader and archive controller */
(function () {
  "use strict";

  const state = {
    loaded: false,
    index: null,
    activeDate: null,
    cache: {},
    theme: localStorage.getItem("sd_dispatch_theme") || "paper", // "paper" (FT salmon) or "oled"
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatInline(text) {
    const safe = esc(text);
    const parts = safe.split("**");
    let out = "";
    for (let i = 0; i < parts.length; i++) {
      out += i % 2 === 1 ? `<strong>${parts[i]}</strong>` : parts[i];
    }
    return out;
  }

  function openLightbox(src, caption) {
    const lb = $("dispatchLightbox");
    if (!lb) return;
    $("dispatchLightboxImg").src = src;
    $("dispatchLightboxCap").textContent = caption || "";
    lb.classList.add("open");
  }

  function closeLightbox() {
    const lb = $("dispatchLightbox");
    if (lb) lb.classList.remove("open");
  }

  function applyTheme() {
    const panel = $("view-dispatch");
    if (!panel) return;
    panel.classList.toggle("dispatch-oled", state.theme === "oled");
    const btn = $("btnDispatchTheme");
    if (btn) {
      btn.textContent = state.theme === "oled" ? "FT Paper" : "Dark OLED";
    }
  }

  function renderArchive() {
    const list = $("dispatchArchiveList");
    if (!list) return;
    const editions = state.index?.editions || [];
    if (!editions.length) {
      list.innerHTML = `<div class="dp-empty">No dispatches published yet.</div>`;
      return;
    }
    list.innerHTML = "";
    editions.forEach((ed) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "dp-arch-item" + (ed.date === state.activeDate ? " active" : "");
      btn.innerHTML = `
        <div class="dp-arch-top">
          <span class="dp-arch-date">${esc(ed.date)}</span>
          <span class="dp-arch-pill ${esc(ed.desk_tone || "normal")}">${esc(ed.desk_action || "DESK")}</span>
        </div>
        <div class="dp-arch-kicker">${esc(ed.kicker)}</div>
        <div class="dp-arch-title">${esc(ed.title)}</div>
        <div class="dp-arch-meta">${esc(ed.read_time_min || 6)} min read</div>
      `;
      btn.addEventListener("click", () => selectEdition(ed.date, true));
      list.appendChild(btn);
    });
  }

  function renderArticle(art) {
    const host = $("dispatchArticle");
    if (!host) return;
    const chartMap = {};
    (art.charts || []).forEach((c) => { chartMap[c.id] = c; });

    const renderChart = (ch) => `
      <figure class="dp-figure" data-src="./${esc(ch.file)}" data-cap="${esc(ch.caption || ch.title || "")}">
        <img src="./${esc(ch.file)}" alt="${esc(ch.title || "")}" loading="lazy" />
        <figcaption><strong>${esc(ch.title || "")}</strong> ${esc(ch.caption || "")} <span class="dp-zoom-hint">Click to enlarge</span></figcaption>
      </figure>
    `;

    const summaryItems = (art.summary_points || [])
      .map((pt) => `<li>${formatInline(pt)}</li>`)
      .join("");

    let tableHtml = "";
    const kt = art.key_table;
    if (kt && kt.headers && kt.rows) {
      const ths = kt.headers
        .map((h, i) => `<th class="${i === 0 ? "l" : "r"}">${esc(h)}</th>`)
        .join("");
      const trs = kt.rows
        .map((r) => `<tr>${r.map((c, i) => `<td class="${i === 0 ? "l" : "r"}">${esc(c)}</td>`).join("")}</tr>`)
        .join("");
      tableHtml = `
        <div class="dp-table-card">
          <div class="dp-table-title">${esc(kt.title || "Macro Tape Snapshot")}</div>
          <div class="dp-table-scroll">
            <table class="dp-table"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table>
          </div>
        </div>
      `;
    }

    const placed = new Set();
    const sectionsHtml = (art.sections || [])
      .map((sec, idx) => {
        const paras = (sec.paragraphs || [])
          .map((p, pIdx) => `<p class="${idx === 0 && pIdx === 0 ? "dp-dropcap" : ""}">${formatInline(p)}</p>`)
          .join("");
        let chHtml = "";
        if (sec.chart_id && chartMap[sec.chart_id]) {
          chHtml = renderChart(chartMap[sec.chart_id]);
          placed.add(sec.chart_id);
        }
        return `<section class="dp-section"><h2>${esc(sec.heading)}</h2>${paras}${chHtml}</section>`;
      })
      .join("");

    const extraCharts = (art.charts || [])
      .filter((c) => !placed.has(c.id))
      .map(renderChart)
      .join("");

    let aboxHtml = "";
    const ab = art.academic_box;
    if (ab && ab.title) {
      const abParas = (ab.paragraphs || []).map((p) => `<p>${formatInline(p)}</p>`).join("");
      aboxHtml = `
        <aside class="dp-academic">
          <div class="dp-academic-kicker">Academic Lens</div>
          <h3>${esc(ab.title)}</h3>
          ${abParas}
        </aside>
      `;
    }

    const sourcesHtml = (art.sources || [])
      .map(
        (s) =>
          `<li><a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${esc(s.title)}</a> <span class="dp-src-meta">(${esc(s.outlet)}${s.date ? ", " + esc(s.date) : ""})</span></li>`
      )
      .join("");

    host.innerHTML = `
      <article class="dp-sheet">
        <div class="dp-rule"></div>
        <div class="dp-masthead">
          <span>SD DESK MACRO DISPATCH</span>
          <span>${esc(art.date)} &middot; ${esc(art.read_time_min || 7)} min read &middot; ${esc(art.word_count || "")} words</span>
        </div>
        <div class="dp-kicker">${esc(art.kicker)}</div>
        <h1 class="dp-headline">${esc(art.title)}</h1>
        <p class="dp-standfirst">${esc(art.standfirst)}</p>
        <div class="dp-action-row">
          <span class="dp-action-badge ${esc(art.desk_tone || "normal")}">DESK SIGNAL: ${esc(art.desk_action)}</span>
          ${art.data_asof ? `<span class="dp-asof-note">${esc(art.data_asof)}</span>` : ""}
        </div>
        <div class="dp-takeaways">
          <div class="dp-takeaways-head">In today's dispatch</div>
          <ul>${summaryItems}</ul>
        </div>
        ${tableHtml}
        ${sectionsHtml}
        ${extraCharts}
        ${aboxHtml}
        <footer class="dp-sources">
          <div class="dp-sources-head">Sources &amp; Academic Research</div>
          <ol>${sourcesHtml}</ol>
          <p class="dp-disclaimer">Compiled from live SD Desk Welford OLS channel scans, current financial reporting, and peer-reviewed academic literature. Not regulated financial advice.</p>
        </footer>
      </article>
    `;

    host.querySelectorAll(".dp-figure").forEach((fig) => {
      fig.addEventListener("click", () => openLightbox(fig.dataset.src, fig.dataset.cap));
    });
    const scroller = $("dispatchReaderScroll");
    if (scroller) scroller.scrollTop = 0;
  }

  async function selectEdition(dateStr, updateHash) {
    state.activeDate = dateStr;
    renderArchive();
    if (updateHash) {
      history.replaceState(null, "", `#dispatch/${dateStr}`);
    }
    const host = $("dispatchArticle");
    if (!state.cache[dateStr]) {
      if (host) host.innerHTML = `<div class="dp-loading">Loading edition ${esc(dateStr)}...</div>`;
      try {
        const r = await fetch(`./data/dispatches/${dateStr}.json?t=${Date.now()}`, { cache: "no-store" });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        state.cache[dateStr] = await r.json();
      } catch (err) {
        if (host) host.innerHTML = `<div class="dp-empty">Could not load edition ${esc(dateStr)} (${esc(err.message)}).</div>`;
        return;
      }
    }
    renderArticle(state.cache[dateStr]);
  }

  async function activate(requestedDate) {
    applyTheme();
    const host = $("dispatchArticle");
    try {
      const r = await fetch(`./data/dispatches/index.json?t=${Date.now()}`, { cache: "no-store" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      state.index = await r.json();
      state.loaded = true;
    } catch (err) {
      if (host) host.innerHTML = `<div class="dp-empty">No Macro Dispatches published yet.</div>`;
      return;
    }

    const editions = state.index?.editions || [];
    if (!editions.length) {
      renderArchive();
      if (host) host.innerHTML = `<div class="dp-empty">No Macro Dispatches published yet.</div>`;
      return;
    }

    const target =
      requestedDate && editions.some((e) => e.date === requestedDate)
        ? requestedDate
        : state.activeDate && editions.some((e) => e.date === state.activeDate)
        ? state.activeDate
        : editions[0].date;

    await selectEdition(target, false);
  }

  function bind() {
    applyTheme();
    $("btnDispatchTheme")?.addEventListener("click", () => {
      state.theme = state.theme === "oled" ? "paper" : "oled";
      localStorage.setItem("sd_dispatch_theme", state.theme);
      applyTheme();
    });
    $("dispatchLightbox")?.addEventListener("click", closeLightbox);
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeLightbox();
    });
  }

  window.SDDispatch = { bind, activate };
})();
