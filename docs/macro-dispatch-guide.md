# SD Desk Macro Dispatch Editorial & Runbook

This guide governs every automated weekday run of the **SD Desk Macro Dispatch**.

## Objective

Produce one genuine, long-form Financial Times-grade macro essay (1,500 to 2,200 words) anchored in today's verified SD Desk Welford OLS data, live news catalysts, and peer-reviewed academic finance or macroeconomics research. The reader must finish the piece knowing what actually moved across global markets today, why it moved, what the academic evidence says about that mechanism, and what it implies for the SD Desk strategy.

## Mandatory 5-Pillar Coverage

Every edition must weave together live numbers from all five pillars of SD Desk:

1. **Core LSE 5-ETF Desk (`CSP1`, `CUKX`, `SJPA`, `AVSG`, `IGL5`)** plus the live monthly allocation rule (`BUY` / `SWEEP` / `PARK`) and countdown to the 1st trading day of the month.
2. **Global Equity Countries (28 benchmarks)**: dispersion between stretched leaders and depressed laggards, plus the biggest 1-week Z-score movers (`dz`).
3. **Sovereign Bond Duration Curves & Commodities**: UK Gilts (`IGLS/IGLT/GLTL/INXG`), US Treasuries (`SHY/IEF/TLT/TIP`), Euro Govt (`IBGS/IBGM/IBGL`), plus key commodities (`GOLD`, `COPPER`, `BRENT`, `NATGAS`).
4. **Crypto (`BTC`, `ETH`, `SOL`)**: where crypto sits on long-run log regression channels relative to liquidity, rates, and risk appetite.
5. **Single-Stock Constituents (~875 names across S&P 500, FTSE 100, Euro Stoxx 50, Nikkei 225)**: sector medians, breadth across SD zones, and notable band crossings or high-R outliers.

## Run Procedure

1. Sync repo:
   ```bash
   git -C /Users/leeslater/projects/sd-desk pull --ff-only origin main
   ```
2. Extract today's verified snapshot and generate the 3 FT-styled PNG charts:
   ```bash
   DATE=$(date -u +%Y-%m-%d)
   python3 /Users/leeslater/projects/sd-desk/scripts/dispatch_snapshot.py --date "$DATE" --out-json /tmp/sd-desk-dispatch-snapshot.json
   ```
   Read `/tmp/sd-desk-dispatch-snapshot.json` and inspect the generated PNG charts to confirm legibility.
3. Run **live web searches** (`search_web`) for:
   - Today's real market catalysts (equity index moves, central bank speeches/decisions, bond yields, FX, oil/gold/copper, crypto flows, major single-stock earnings/news behind the SD Desk movers and crossings).
   - At least **two verified academic papers or working papers** (NBER, BIS, IMF, Journal of Finance, JFE, RFS, QJE, AER, FAJ) that illuminate the central macro mechanism of today's essay (e.g., yield-curve duration premia, international valuation dispersion, mean reversion vs momentum, dollar liquidity and crypto beta, small-cap value spreads). Verify authors, years, and URLs via live search. Never fabricate a citation or paper title.
4. Draft the edition JSON at `/tmp/sd-desk-dispatch-draft.json` with this exact schema:
   - `date`: `"YYYY-MM-DD"`
   - `kicker`: short FT-style rubric (e.g., `"GLOBAL MACRO & ALLOCATION"`)
   - `title`: crisp, journalistic headline (max 14 words)
   - `standfirst`: 1-2 sentence FT deck summarising the core tension
   - `desk_action`: exact recommendation action from snapshot (e.g., `"BUY CSP1 + SWEEP IGL5"`)
   - `desk_tone`: `"deploy"` | `"normal"` | `"park"`
   - `data_asof`: human-readable freshness stamp (e.g., `"Core LSE 2026-11-30 · Global Radar 2026-11-30"`)
   - `summary_points`: 4 crisp bullet strings (use `**bold lead-in:**` style)
   - `key_table`: `{"title": "...", "headers": [...], "rows": [[...], ...]}` covering key cross-asset Z-scores and closes
   - `sections`: 5 to 6 narrative sections (`{"heading": "...", "paragraphs": [...], "chart_id": "cross-asset" | "countries" | "bond-curves" | null}`) placing all three charts naturally inside the narrative
   - `academic_box`: `{"title": "...", "paragraphs": [...]}` deep-diving into the empirical literature behind today's dominant macro trade-off
   - `charts`: copy the `generated_charts` array from the snapshot JSON
   - `sources`: array of `{"title": "...", "outlet": "...", "date": "...", "url": "..."}` covering every live news catalyst and academic paper cited
5. Validate, publish, and dry-run the email renderer:
   ```bash
   python3 /Users/leeslater/projects/sd-desk/scripts/publish_dispatch.py publish --input /tmp/sd-desk-dispatch-draft.json
   python3 /Users/leeslater/projects/sd-desk/scripts/publish_dispatch.py email --date "$DATE" --dry-run
   ```
6. Commit and push to `origin/main` (which automatically deploys GitHub Pages and triggers `.github/workflows/dispatch-email.yml` to send the rich HTML email with embedded charts):
   ```bash
   git -C /Users/leeslater/projects/sd-desk add public/data/dispatches/
   git -C /Users/leeslater/projects/sd-desk commit -m "dispatch: $DATE macro briefing"
   git -C /Users/leeslater/projects/sd-desk push origin main
   ```

## Writing Standards

- **British English**, active voice, vivid but disciplined Financial Times journalism (think Lex meets Unhedged meets Weekend FT).
- **Narrative first, numbers woven in**: build a coherent macro argument linking rates, FX, countries, commodities, crypto, and single stocks rather than reciting a table row by row.
- **Strict punctuation rules**: never use semicolons, em dashes, or en dashes. Use colons, commas, parentheses, hyphens, or clean separate sentences.
- **No stale or hypothetical filler**: every catalyst must be grounded in today's live search results with dates, and every number must match `/tmp/sd-desk-dispatch-snapshot.json`.
- **Never repeat yesterday's angle**: check `public/data/dispatches/index.json` first to see recent headlines and focus today's framing on what actually shifted.
