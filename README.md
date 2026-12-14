# SD Desk

TradingView-styled 5-ETF standard deviation channel dashboard, normalised regression overlay, zero-prior algebraic lump-sum allocator, and daily email briefing for `CSP1`, `CUKX`, `SJPA`, `SEMA` (iShares MSCI EM) and `IGL5` (spliced with `IGLS.L` back to April 2009).

The Global Radar adds three more views on the same Welford OLS maths:

- **Countries** draws a world choropleth coloured by each benchmark index's live Z-score, with a sortable channel table for 28 developed and major emerging markets.
- **Macro** carries the UK, US and Euro government bond duration curves as a matrix, plus commodities and crypto channels.
- **Scanner** ranks every FTSE 100, S&P 500, Euro Stoxx 50 and Nikkei 225 constituent, every Trading 212 ETF and every AIC investment trust (VCTs excluded) by SD position. Funds sit in one ETFs & Trusts tab with an ETF or IT badge and a type (broad market, technology, sector, factor, bonds and so on). The Scanner has band-crossing alerts, zone chips, a Pearson R filter and CSV export.

Every Scanner row, country and macro instrument also carries the Chande Trend Meter (CTM) on daily, weekly and monthly bars (columns CTM D, CTM W, CTM M). Click a CTM header to sort high to low, and click it again to sort low to high. `ctm.py` holds the formula, a port of `research/ctm_rebuild/ctm_rebuild.pine`: 50 + 50 x (0.60 Bollinger position at 20/50/75/100 bars + 0.15 100-bar change over 3 sd + 0.15 (RSI 14 - 50)/50 + 0.10 2-bar breakout). It is a reconstruction of the StockCharts CTM, not the official formula. A reading needs 101 bars, so the monthly column is blank for anything with less than about 8.5 years of history. The Top 20 view uses the same formula with a 6-bar EMA signal line for its direction arrow.

Any row, map country or matrix cell opens the same OLED SD channel chart modal.

The **Returns** view ranks every Trading 212 ETF by annualised total return in GBP over 1, 2, 3, 5, 10 and 15 years, with dividends reinvested. It shows a top-20 bar chart for the chosen period, a sortable table, type chips (leveraged, inverse and cash funds are off by default), a search box, a one-line-per-fund switch that merges Acc and Dist classes, and CSV export. Each ticker links to its justETF profile.

Live dashboard: https://soylee22.github.io/sd-desk/

## Automation (GitHub Actions)

GitHub starts scheduled runs late. cron-job.org calls the `Dispatch due jobs` workflow every 10 minutes. It runs `scripts/dispatch_due.py` on GitHub's runners and starts any workflow whose slot passed without a run. A launchd agent on Lee's Mac runs the same script as a backup. Details: [docs/external-trigger.md](docs/external-trigger.md).

- **Hourly market refresh & Pages deploy** (`.github/workflows/site-refresh.yml`): fetches LSE GBP bars via `yfinance`, recomputes exact Welford Log/Linear OLS channels, updates `public/data/market_data.{json,js}`, and deploys `public/` to GitHub Pages.
- **Daily global radar scan** (`.github/workflows/global-radar.yml`): runs `fetch_global.py` at 22:15 UTC on weekdays, after the US close. It scans 28 country benchmarks, 22 macro and bond instruments, about 875 index constituents and about 3,000 funds with 2 or more years of history into `public/data/global_macro.json`, `public/data/global_stocks.json` and `public/data/global_funds.json`. Before the scan, `scripts/build_fund_universes.py` refreshes the fund lists from the T212 instrument API and the AIC compare page, and keeps the committed lists if a source fails. The workflow validates the counts and the JSON, then deploys Pages. It shares the `sd-desk-main` concurrency group with the hourly refresh so the two never deploy at once.
- **Weekly ETF returns** (`.github/workflows/etf-returns.yml`): runs `scripts/fetch_etf_returns.py` on Sunday at 06:40 UTC. It reads the justETF GBP total-return series for each ISIN in `universes/t212_etfs.json`, one call at a time at about 1.3 calls a second, because justETF answers HTTP 429 to faster use. It writes `public/data/etf_returns.json` and `public/data/etf_returns_status.json`, then deploys Pages. A daily move above 25% (75% for leveraged, inverse and crypto funds) counts as a data error and is set to zero. `HISTORY_START` in the script drops the prices of a fund before its real launch when justETF shows an older fund's prices (one case on 8 Dec 2026: Amundi Gold Miners before 2024).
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
| `public/data/market_data.{json,js}` | `fetch_data.py` | The five desk sleeves (`CSP1`, `CUKX`, `SJPA`, `SEMA`, `IGL5`), full daily and weekly series |
| `public/data/global_macro.json` | `fetch_global.py` | 28 country benchmarks and 22 macro instruments: full weekly series, the 2,500-trading-day daily window, and four stat blocks each |
| `public/data/global_stocks.json` | `fetch_global.py` | About 875 constituents in compact array rows, four stat blocks each plus a 100-point weekly price sample for the chart modal |
| `public/data/global_funds.json` | `fetch_global.py` | T212 ETFs and AIC trusts in the same row format plus `kind` (ETF or IT) and `detail` (AIC sector) |
| `universes/t212_etfs.json`, `universes/uk_investment_trusts.json` | `scripts/build_fund_universes.py` | Fund lists: one listing per ISIN (London first), Yahoo symbol, name, type |
| `public/data/world_map.json` | vendored, static | Natural Earth 110m country outlines, pre-projected to a 1000x500 equirectangular viewBox and keyed by ISO-3166 alpha-2 |
| `universes/*.json` | committed fallback | Constituent lists used when the optional Wikipedia refresh fails |
