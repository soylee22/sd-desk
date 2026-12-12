/* SD Desk data status: last scan, schedule and next scheduled run for each GitHub Actions job.
   Cron lines come from market_data.json "schedules", which fetch_data.py reads from .github/workflows.
   GitHub cron runs in UTC. The panel shows UK time. */
(function () {
  "use strict";

  const UK = "Europe/London";
  const JOBS = [
    {
      key: "prices", wf: "site-refresh", label: "ETF prices & channels",
      covers: "Quadrants · Normalised · Lump Sum · SWDA · Watchlist",
      note: "Also runs after every push to main.",
    },
    {
      key: "radar", wf: "global-radar", label: "Global radar",
      covers: "Countries · Macro · Scanner · Valuation",
      note: "Runs after the US close.",
    },
    {
      key: "returns", wf: "etf-returns", label: "ETF returns",
      covers: "Returns",
      note: "About 50 minutes per run.",
    },
    {
      key: "email", wf: "daily-email", label: "Daily email",
      covers: "Inbox briefing",
      note: "Sends once per weekday. Later slots only retry a failed send.",
      oncePerDay: true,
    },
  ];
  const ext = { radar: null, email: null, returns: null };

  /* ---------- cron (UTC) ---------- */
  function field(spec, lo, hi) {
    const set = new Set();
    spec.split(",").forEach((part) => {
      const [rng, stepStr] = part.split("/");
      const step = stepStr ? Number(stepStr) : 1;
      let a = lo, b = hi;
      if (rng !== "*") {
        const ab = rng.split("-").map(Number);
        a = ab[0]; b = ab.length > 1 ? ab[1] : (stepStr ? hi : ab[0]);
      }
      for (let v = a; v <= b; v += step) set.add(v === 7 && hi === 6 ? 0 : v);
    });
    return set;
  }
  function parseCron(expr) {
    const f = expr.trim().split(/\s+/);
    return { m: field(f[0], 0, 59), h: field(f[1], 0, 23), dom: field(f[2], 1, 31), mon: field(f[3], 1, 12), dow: field(f[4], 0, 6), domAny: f[2] === "*", dowAny: f[4] === "*" };
  }
  function matches(c, d) {
    if (!c.m.has(d.getUTCMinutes()) || !c.h.has(d.getUTCHours()) || !c.mon.has(d.getUTCMonth() + 1)) return false;
    const domOk = c.dom.has(d.getUTCDate());
    const dowOk = c.dow.has(d.getUTCDay());
    if (c.domAny && c.dowAny) return true;
    if (c.domAny) return dowOk;
    if (c.dowAny) return domOk;
    return domOk || dowOk;
  }
  // Scan minute by minute (max 9 days). dir = +1 for next, -1 for previous.
  function scan(crons, from, dir, skip) {
    const d = new Date(from.getTime());
    d.setUTCSeconds(0, 0);
    if (dir > 0) d.setUTCMinutes(d.getUTCMinutes() + 1);
    for (let i = 0; i < 9 * 1440; i++) {
      if (crons.some((c) => matches(c, d)) && !(skip && skip(d))) return new Date(d.getTime());
      d.setUTCMinutes(d.getUTCMinutes() + dir);
    }
    return null;
  }

  /* ---------- formatting ---------- */
  const fmtWhen = (d) => d ? new Intl.DateTimeFormat("en-GB", { timeZone: UK, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }).format(d) : "unknown";
  const fmtHm = (d) => new Intl.DateTimeFormat("en-GB", { timeZone: UK, hour: "2-digit", minute: "2-digit" }).format(d);
  const ukDate = (d) => new Intl.DateTimeFormat("en-CA", { timeZone: UK }).format(d);
  function rel(ms) {
    const neg = ms < 0;
    let m = Math.round(Math.abs(ms) / 60000);
    const dys = Math.floor(m / 1440); m -= dys * 1440;
    const h = Math.floor(m / 60); m -= h * 60;
    const txt = dys ? `${dys}d ${h}h` : (h ? `${h}h ${m}m` : `${m}m`);
    return neg ? `${txt} ago` : `in ${txt}`;
  }
  const DOW = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  function dowText(c) {
    if (c.dowAny) return "Daily";
    const ds = [...c.dow].sort((a, b) => a - b);
    const run = ds.length > 2 && ds.every((v, i) => i === 0 || v === ds[i - 1] + 1);
    return run ? `${DOW[ds[0]]} to ${DOW[ds[ds.length - 1]]}` : ds.map((v) => DOW[v]).join(", ");
  }
  // Human schedule in UK time, one line per cron day pattern.
  function scheduleText(exprs) {
    const groups = new Map();
    exprs.forEach((e) => {
      const c = parseCron(e);
      const key = dowText(c);
      const ref = new Date(); // UK offset of today is fine for a label
      const times = [];
      [...c.h].sort((a, b) => a - b).forEach((h) => [...c.m].sort((a, b) => a - b).forEach((m) => {
        const t = new Date(Date.UTC(ref.getUTCFullYear(), ref.getUTCMonth(), ref.getUTCDate(), h, m));
        times.push(t);
      }));
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(...times);
    });
    const out = [];
    groups.forEach((times, days) => {
      times.sort((a, b) => a - b);
      const hourly = times.length > 3 && times.every((t, i) => i === 0 || t - times[i - 1] === 3600000);
      const txt = hourly ? `hourly ${fmtHm(times[0])} to ${fmtHm(times[times.length - 1])}` : times.map(fmtHm).join(", ");
      out.push(`${days} ${txt}`);
    });
    return out.join(" · ") + " UK";
  }

  /* ---------- state ---------- */
  function lastFor(key, data) {
    if (key === "prices") return data && data.generated_at ? new Date(data.generated_at) : null;
    if (key === "radar") {
      const s = ext.radar;
      if (!s) return null;
      const ts = [s.macro_generated_at, s.stocks_generated_at].filter(Boolean).map((x) => new Date(x));
      return ts.length ? new Date(Math.max.apply(null, ts)) : null;
    }
    if (key === "email") return ext.email && ext.email.sent_at ? new Date(ext.email.sent_at) : null;
    if (key === "returns") return ext.returns && ext.returns.generated ? new Date(ext.returns.generated.replace(/Z$/, ":00Z")) : null;
    return null;
  }

  function evaluate(job, data, now) {
    const exprs = (data && data.schedules && data.schedules[job.wf]) || [];
    const crons = exprs.map(parseCron);
    const last = lastFor(job.key, data);
    const sentDay = last ? ukDate(last) : null;
    const skip = job.oncePerDay ? (d) => sentDay && ukDate(d) === sentDay : null;
    const next = crons.length ? scan(crons, now, +1, skip) : null;
    const prev = crons.length ? scan(crons, now, -1, null) : null;
    let status = "ok";
    let statusTxt = "Up to date";
    if (!last) { status = "unknown"; statusTxt = "No record yet"; }
    else if (prev && last.getTime() < prev.getTime() - 15 * 60000) {
      // A once-per-day job counts as done for a slot if it sent on that slot's UK day.
      if (job.oncePerDay && sentDay === ukDate(prev)) { status = "ok"; }
      else {
        const late = now - prev;
        status = late > 12 * 3600000 ? "stale" : "late";
        statusTxt = `Slot ${fmtHm(prev)} not run yet (${rel(-late).replace(" ago", "")} late)`;
      }
    }
    return { exprs, last, next, prev, status, statusTxt };
  }

  /* ---------- render ---------- */
  function render() {
    const data = (window.SD_DESK_DATA_LIVE && window.SD_DESK_DATA_LIVE()) || window.SD_DESK_DATA;
    const now = new Date();
    const host = document.getElementById("dataStatus");
    const pill = document.getElementById("dataStatusPill");
    const results = JOBS.map((j) => ({ job: j, r: evaluate(j, data, now) }));
    if (host) {
      host.innerHTML = `
        <div class="ds-head">Data status <span>UK time</span></div>
        ${results.map(({ job, r }) => `
          <div class="ds-row ds-${r.status}">
            <div class="ds-top"><span class="ds-dot"></span><strong>${job.label}</strong><span class="ds-state">${r.statusTxt}</span></div>
            <div class="ds-covers">${job.covers}</div>
            <div class="ds-kv"><span>${job.key === "email" ? "Last sent" : "Last scan"}</span><span>${fmtWhen(r.last)}${r.last ? ` · ${rel(r.last - now)}` : ""}</span></div>
            <div class="ds-kv"><span>Next due</span><span>${r.next ? `${fmtWhen(r.next)} · ${rel(r.next - now)}` : "no schedule"}</span></div>
            <div class="ds-sched">${r.exprs.length ? scheduleText(r.exprs) : ""}${job.note ? ` · ${job.note}` : ""}</div>
          </div>`).join("")}
        <div class="ds-row ds-info">
          <div class="ds-top"><span class="ds-dot"></span><strong>Portfolio (T212)</strong><span class="ds-state">Encrypted</span></div>
          <div class="ds-covers">Snapshot taken with each price and radar run, encrypted with your view password. On your Mac, server.py reads it live.</div>
        </div>
        <div class="ds-foot">GitHub starts scheduled jobs late when its queue is busy (1 to 10 hours in the week to 28 Nov 2026). Since 30 Nov cron-job.org calls a watchdog every 10 minutes that starts any missed slot.</div>`;
    }
    if (pill) {
      const p = results[0].r;
      const worst = results.some((x) => x.r.status === "stale") ? "stale" : (results.some((x) => x.r.status === "late") ? "late" : "ok");
      pill.className = `tv-range-btn ds-pill ds-${worst}`;
      pill.innerHTML = `<span class="ds-dot"></span>Prices ${p.last ? fmtHm(p.last) : "--"} · next ${p.next ? fmtHm(p.next) : "--"}`;
      pill.title = results.map(({ job, r }) => `${job.label}: last ${fmtWhen(r.last)}, next ${fmtWhen(r.next)}`).join("\n");
    }
  }

  async function loadExt() {
    const get = async (u) => {
      try {
        const r = await fetch(`${u}?t=${Date.now()}`, { cache: "no-store" });
        return r.ok ? r.json() : null;
      } catch (_) { return null; }
    };
    const [radar, email, returns] = await Promise.all([get("./data/global_status.json"), get("./data/last_daily.json"),
      get("./data/etf_returns_status.json")]);
    if (radar) ext.radar = radar;
    if (email) ext.email = email;
    if (returns) ext.returns = returns;
    render();
  }

  function bind() {
    const pill = document.getElementById("dataStatusPill");
    if (pill) pill.addEventListener("click", () => {
      if (document.body.classList.contains("rail-collapsed")) document.getElementById("btnToggleRail")?.click();
      document.getElementById("dataStatus")?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    render();
    loadExt();
    setInterval(render, 60000);
    setInterval(loadExt, 900000);
  }

  window.SDStatus = { render, parseCron, scan };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", bind);
  else bind();
})();
