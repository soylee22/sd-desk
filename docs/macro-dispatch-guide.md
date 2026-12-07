# SD Desk Macro Dispatch Editorial & Runbook

This guide governs every automated weekday run of the **SD Desk Macro Dispatch**. A Claude cloud routine runs it each weekday at 22:45 UTC, after the global radar scan. Run every command from the repository root.

## Objective

Write one genuinely readable, Financial Times-grade markets column (1,200 to 1,800 words) anchored in today's verified SD Desk data, live financial news, and 1 to 2 peer-reviewed academic papers. Read like a sharp London columnist (Unhedged, Lex, Katie Martin, John Authers), never like an automated screener readout.

## Six-Beat Editorial Rotation

SD Desk now covers six distinct corners of global markets. **Do not cram all six into every edition.** Pick **one primary beat** (plus at most one natural companion angle) where something genuinely interesting moved, broke trend, or opened an unexpected divergence today.

Check `recent_editions` inside `/tmp/sd-desk-dispatch-snapshot.json` before choosing. **Never lead with the same `beat` used in the previous two editions** unless a genuine market shock forces it.

| Beat slug (`beat`) | Website territory | Natural story angles | Best charts to pick |
|---|---|---|---|
| `top20-rotation` | **Top 20 Mega-Caps & Core ETFs (21M SMA + CTM)** | Which global giants just slipped below their 21-month average, momentum cracks vs hold-outs, AI/chip dispersion, US vs Asian mega-caps (TSMC, Samsung, SK Hynix) | `top20-sma`, `stocks-sectors` |
| `funds-trusts` | **Global Funds Scanner (2,700+ T212 ETFs & 242 AIC Investment Trusts)** | London listed private equity or property trust pain vs equity-income strength, high-yield vs floating-rate credit ETFs, thematic booms and busts, closed-end vs ETF behaviour | `funds-sectors`, `cross-asset` |
| `single-stocks` | **Global Single Stocks (~869 S&P 500, FTSE 100, Euro Stoxx 50, Nikkei 225)** | Index breadth lying beneath calm headlines, sector rotation (banks/utilities vs software/luxury), fallen high-fit compounders vs crowded defensives | `stocks-sectors`, `countries` |
| `bonds-commodities` | **Sovereign Curves, Inflation & Real Assets** | Front-end carry vs long-end pain across UK gilts, US Treasuries and Euro bonds, real yields and linkers, gold vs copper vs crude oil | `bond-curves`, `cross-asset` |
| `countries-fx` | **28 National Equity Benchmarks & Sterling Lens** | Winners vs laggards across developed and emerging markets, weekly Z-score jumps, policy catalysts, sterling total return vs local indices | `countries`, `cross-asset` |
| `core-liquidity` | **Core 7-Sleeve Desk, SWDA Signals & Crypto Liquidity** | Payday allocation tension, SWDA stock/bond tilt shifts, sterling compounding, Bitcoin/crypto acting as a global liquidity barometer | `cross-asset`, `top20-sma` or `bond-curves` |

The `DESK SIGNAL` badge at the top of the page already reports the Core 7-sleeve monthly rule every day. Do **not** force a paragraph reciting `CSP1`, `CUKX`, `SJPA`, `TMPL`, `ATT`, `XWHS`, and `IGL5` into an article about London investment trusts or Nvidia unless it connects naturally or payday is within three trading days.

## Writing Standards (How a Real Human Writes)

- **Write the story, not the spreadsheet.** Lead with an economic or market tension a human investor cares about: why listed private equity trusts are trading as if rates will never fall, why Nvidia and Meta are cracking while Apple shrugs, why FTSE breadth looks healthier than the S&P 500.
- **Keep SD/Z jargon out of the prose.** Exact Z-scores, closes, and tickers belong in `key_table` and the charts. Across the entire narrative body, use **at most 4 to 6 explicit "SD" or Z-score figures**. Everywhere else, translate statistical distance into plain English ("trading well below its decade trend", "stretched far ahead of its post-2010 pace", "its deepest pullback in three years", "just clinging to its 21-month moving average").
- **Never treat a Z-score as a cause or prophecy.**
  - **NEVER write:** *"Gilts sit high (+1.94 SD) while gold sits low (+0.30 SD) and TLT sits at -2.09 SD, signifying buying exhaustion."*
  - **NEVER write:** Parenthetical ticker dumps such as *"Hermès (RMS.PA, -3.69 SD, R = 0.937), Fair Isaac (FICO, -3.65 SD, R = 0.940), Intuit (INTU, -3.32 SD, R = 0.830), Oracle (ORCL, -3.15 SD, R = 0.943)..."*
  - **WRITE LIKE THIS INSTEAD:** *"The market is not selling everything indiscriminately. It is quietly repricing anything whose payoff sits a decade out. Software compounders from Intuit to ServiceNow have taken the same medicine as thirty-year Treasuries, while boring cash-generative lenders and utilities sit near the top of their post-2010 ranges."*
- **Natural pacing and British English:** Use active voice, plain words, and varied sentence lengths. Some paragraphs should be two punchy sentences; others can unspool an argument. Never pad to hit a word count. Never narrate your own framework ("Look across SD Desk's five pillars and the pattern jumps off the page").
- **Strict punctuation:** Never use semicolons, em dashes, or en dashes anywhere in the JSON. Use colons, commas, parentheses, hyphens, or clean separate sentences.
- **Grounded facts only:** Every news catalyst must come from today's live web search with real dates and sources. Every market figure must match `/tmp/sd-desk-dispatch-snapshot.json`. Never invent a citation, author, or paper title.

## Run Procedure

Run each command cleanly as written (avoid shell subshell wrappers like `$(date ...)` so unattended permission grants match cleanly):

1. Sync the repo and install the chart libraries:
   ```bash
   git pull --ff-only origin main
   pip install matplotlib numpy
   ```
2. Build today's full multi-pillar snapshot and render the 6 candidate FT charts (the script defaults to today's UTC date and `/tmp/sd-desk-dispatch-snapshot.json`):
   ```bash
   python3 scripts/dispatch_snapshot.py
   ```
   Read `/tmp/sd-desk-dispatch-snapshot.json`. Check `recent_editions` so you rotate away from the last two beats. Pick today's single strongest story beat and select **2 or 3 charts** from `generated_charts` that genuinely illustrate that story. Visually inspect those chosen PNGs under `public/data/dispatches/charts/` to verify legibility.
3. Run **live web searches** (the WebSearch tool) for:
   - The real market catalysts behind today's chosen story (earnings, central banks, bond yields, fund flows, trust discounts, macro releases, geopolitics).
   - **1 or 2 verified academic or policy papers** (NBER, BIS, IMF, Journal of Finance, JFE, RFS, JPE, FAJ) that genuinely explain the economic mechanism at the heart of today's column. Verify authors, year, and URL.
4. Write `/tmp/sd-desk-dispatch-draft.json` using this exact schema:
   - `date`: `"YYYY-MM-DD"` (exact `edition_date` from the snapshot)
   - `beat`: one of `"top20-rotation"`, `"funds-trusts"`, `"single-stocks"`, `"bonds-commodities"`, `"countries-fx"`, `"core-liquidity"`
   - `kicker`: short FT-style rubric matching the beat (e.g., `"LONDON MARKETS & TRUSTS"`, `"MEGA-CAP ROTATION"`, `"RATES & REAL ASSETS"`, `"GLOBAL EQUITIES"`)
   - `title`: crisp journalistic headline (max 14 words, no clichés)
   - `standfirst`: 1 to 2 sentences framing the real-world tension in plain English (zero Z-score jargon)
   - `desk_action`: exact recommendation action from snapshot (e.g., `"BUY CSP1 + SWEEP IGL5"`)
   - `desk_tone`: `"deploy"` | `"normal"` | `"park"`
   - `data_asof`: concise freshness stamp from `data_freshness`
   - `summary_points`: 3 to 4 sharp bullet takeaways (`**Bold lead-in:** ...`), written in natural English rather than raw ticker lists
   - `key_table`: `{"title": "...", "headers": [...], "rows": [[...], ...]}` — 6 to 10 focused rows supporting *today's story* (not a mandatory dump of every asset class)
   - `sections`: 4 to 5 narrative sections (`{"heading": "...", "paragraphs": [...], "chart_id": "<chosen-chart-id>" | null}`) placing only your 2 to 3 chosen charts where they belong in the argument
   - `academic_box`: `{"title": "...", "paragraphs": [...]}` — 2 crisp paragraphs linking 1 to 2 verified papers to today's exact market puzzle
   - `charts`: the **2 or 3** objects copied from `generated_charts` that you actually reference in `sections` (any unreferenced charts generated for today's date are automatically pruned by `publish_dispatch.py`)
   - `sources`: array of `{"title": "...", "outlet": "...", "date": "...", "url": "..."}` covering every news story and paper cited
5. Validate, publish (which also prunes unused PNGs for today's date and checks punctuation/style), and dry-run the email renderer:
   ```bash
   python3 scripts/publish_dispatch.py publish --input /tmp/sd-desk-dispatch-draft.json
   python3 scripts/publish_dispatch.py email --dry-run
   ```
6. Commit the edition to a branch named `claude/dispatch-YYYY-MM-DD` (the edition date) and push that branch. Do not push to `main`. The workflow `.github/workflows/dispatch-land.yml` copies `public/data/dispatches/` onto `main`, starts the Pages deploy, sends the Dispatch email and deletes the branch. Put no AI attribution in the commit message: no `Co-Authored-By` trailer and no session link.
   ```bash
   git checkout -b claude/dispatch-YYYY-MM-DD
   git add public/data/dispatches/
   git commit -m "dispatch: YYYY-MM-DD"
   git push origin claude/dispatch-YYYY-MM-DD
   ```
