# SD Desk

TradingView-styled 7-sleeve standard deviation channel dashboard, normalised regression overlay, zero-prior algebraic lump-sum allocator, and daily email briefing for `CSP1`, `CUKX`, `SJPA`, `TMPL` (Temple Bar Investment Trust, total return rebuilt from the Yahoo close plus dividends because Yahoo's adjusted close leaves them out), `ATT` (Allianz Technology Trust, no dividend), `XWHS` (Xtrackers MSCI World Health Care, spliced with `IXJ` × `GBP=X` before August 2023 because Yahoo's earlier `XWHS.L` closes are USD-based), and `IGL5` (spliced with `IGLS.L` back to April 2009). The equity channels start in September 2010.

The Global Radar adds three more views on the same Welford OLS maths:

- **Countries** draws a world choropleth coloured by each benchmark index's live Z-score, with a sortable channel table for 28 developed and major emerging markets.
- **Macro** carries the UK, US and Euro government bond duration curves as a matrix, plus commodities and crypto channels.
- **Scanner** ranks every FTSE 100, S&P 500, Euro Stoxx 50 and Nikkei 225 constituent, every Trading 212 ETF and every AIC investment trust (VCTs excluded) by SD position. Funds sit in one ETFs & Trusts tab with an ETF or IT badge and a type (broad market, technology, sector, factor, bonds and so on). The Scanner has band-crossing alerts, zone chips, a Pearson R filter and CSV export.

Any row, map country or matrix cell opens the same OLED SD channel chart modal.

Live dashboard: https://soylee22.github.io/sd-desk/

## Automation (GitHub Actions)

GitHub starts scheduled runs late. cron-job.org calls the `Dispatch due jobs` workflow every 10 minutes. It runs `scripts/dispatch_due.py` on GitHub's runners and starts any workflow whose slot passed without a run. A launchd agent on Lee's Mac runs the same script as a backup. Details: [docs/external-trigger.md](docs/external-trigger.md).

- **Hourly market refresh & Pages deploy** (`.github/workflows/site-refresh.yml`): fetches LSE GBP bars via `yfinance`, recomputes exact Welford Log/Linear OLS channels, updates `public/data/market_data.{json,js}`, and deploys `public/` to GitHub Pages.
- **Daily global radar scan** (`.github/workflows/global-radar.yml`): runs `fetch_global.py` at 22:15 UTC on weekdays, after the US close. It scans 28 country benchmarks, 22 macro and bond instruments, about 875 index constituents and about 3,000 funds with 2 or more years of history into `public/data/global_macro.json`, `public/data/global_stocks.json` and `public/data/global_funds.json`. Before the scan, `scripts/build_fund_universes.py` refreshes the fund lists from the T212 instrument API and the AIC compare page, and keeps the committed lists if a source fails. The workflow validates the counts and the JSON, then deploys Pages. It shares the `sd-desk-main` concurrency group with the hourly refresh so the two never deploy at once.
- **Weekday morning email briefing** (`.github/workflows/daily-email.yml`): sends a private HTML and plain-text report with payday countdown, live Z-scores, zero-prior algebraic multipliers, and an optional in-memory read-only Trading 212 summary via GitHub Actions Secrets (`GMAIL_APP_PASSWORD`, `T212_KEY_ID`, `T212_SECRET`). Private account balances are never committed to git.
- **Password-locked portfolio on the hosted site** (`scripts/publish_t212.py`): each price and radar deploy reads Trading 212 and writes `public/data/t212.enc.json` into the Pages artifact only. The file is AES-256-GCM encrypted with a key derived from the `SD_DESK_VIEW_PASSWORD` secret (PBKDF2-SHA256, 600,000 iterations). The Portfolio tab asks for that password and decrypts in the browser. Set or change it with `gh secret set SD_DESK_VIEW_PASSWORD`. Use 16 or more random characters, because anyone can download the encrypted file and try passwords offline.

## Local Usage (with Live Browser T212 Sync)

```bash
python3 fetch_data.py
python3 server.py
```

Open `http://127.0.0.1:8765`.

## Data layout

| File | Built by | Contents |
|---|---|---|
| `public/data/market_data.{json,js}` | `fetch_data.py` | The seven desk sleeves (`CSP1`, `CUKX`, `SJPA`, `TMPL`, `ATT`, `XWHS`, `IGL5`), full daily and weekly series |
| `public/data/global_macro.json` | `fetch_global.py` | 28 country benchmarks and 22 macro instruments: full weekly series, the 2,500-trading-day daily window, and four stat blocks each |
| `public/data/global_stocks.json` | `fetch_global.py` | About 875 constituents in compact array rows, four stat blocks each plus a 100-point weekly price sample for the chart modal |
| `public/data/global_funds.json` | `fetch_global.py` | T212 ETFs and AIC trusts in the same row format plus `kind` (ETF or IT) and `detail` (AIC sector) |
| `universes/t212_etfs.json`, `universes/uk_investment_trusts.json` | `scripts/build_fund_universes.py` | Fund lists: one listing per ISIN (London first), Yahoo symbol, name, type |
| `public/data/world_map.json` | vendored, static | Natural Earth 110m country outlines, pre-projected to a 1000x500 equirectangular viewBox and keyed by ISO-3166 alpha-2 |
| `universes/*.json` | committed fallback | Constituent lists used when the optional Wikipedia refresh fails |
