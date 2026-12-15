"""Rate every live Scanner stock, ETF and trust on the monthly EMA ribbon and Auto Fib.

Universe: the rows in public/data/global_stocks.json and global_funds.json.
Prices: Yahoo monthly bars, split-adjusted, NOT dividend-adjusted (auto_adjust=False),
which matches a default TradingView chart. The last bar is the month in progress.

    python3 research/ema_fib/scan.py            # download (cached 12 h) and rate
    python3 research/ema_fib/scan.py --refresh  # force a fresh download
"""
from __future__ import annotations

import json
import pickle
import sys
import time
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from ema_fib import _pull as pull, clean_monthly as clean, rate, to_months  # noqa: E402

CACHE = ROOT / "research" / "data" / "ema_fib_monthly_raw.pkl"
OUT = ROOT / "research" / "data" / "ema_fib_monthly.csv"
BATCH = 100
NO_BREAK_CHECK = {"Leveraged / inverse", "Crypto"}


def universe() -> list[dict]:
    alts = {}
    for f in ("t212_etfs.json", "uk_investment_trusts.json"):
        for r in json.loads((ROOT / "universes" / f).read_text()):
            if r.get("alt"):
                alts[r["ticker"]] = r["alt"]
    out = []
    for f in ("global_stocks.json", "global_funds.json"):
        d = json.loads((ROOT / "public" / "data" / f).read_text())
        fi = {k: i for i, k in enumerate(d["fields"])}
        for r in d["rows"]:
            kind = r[fi["kind"]] if "kind" in fi else "Stock"
            out.append({"ticker": r[fi["ticker"]], "name": r[fi["name"]],
                        "group": r[fi["index"]] if kind == "Stock" else kind,
                        "sector": r[fi["sector"]], "kind": kind, "alt": alts.get(r[fi["ticker"]])})
    return out


def download(u: list[dict], refresh: bool) -> dict[str, pd.DataFrame]:
    if CACHE.exists() and not refresh and time.time() - CACHE.stat().st_mtime < 12 * 3600:
        return pickle.loads(CACHE.read_bytes())
    syms = [r["ticker"] for r in u]
    got: dict[str, pd.DataFrame] = {}
    for i in range(0, len(syms), BATCH):
        got.update(pull(syms[i:i + BATCH]))
        print(f"  {min(i + BATCH, len(syms))}/{len(syms)} asked, {len(got)} returned", flush=True)
    for pause in (15, 30):
        miss = [s for s in syms if s not in got]
        if not miss:
            break
        time.sleep(pause)
        for i in range(0, len(miss), 25):
            got.update(pull(miss[i:i + 25]))
        print(f"  retry: {len([s for s in syms if s not in got])} still missing", flush=True)
    alt = {r["alt"]: r["ticker"] for r in u if r["ticker"] not in got and r.get("alt")}
    if alt:
        for s, df in pull(list(alt)).items():
            got[alt[s]] = df
    CACHE.write_bytes(pickle.dumps(got))
    return got


def main() -> int:
    u = universe()
    print(f"universe: {len(u)}")
    frames = download(u, "--refresh" in sys.argv)
    rows, repaired = [], 0
    for r in u:
        df = frames.get(r["ticker"])
        if df is None or df.empty:
            continue
        m, n = clean(to_months(df), r["kind"] != "Stock" and r["sector"] not in NO_BREAK_CHECK)
        repaired += n > 0
        if len(m) < 12:
            continue
        rows.append({"ticker": r["ticker"], "name": r["name"], "group": r["group"],
                     "sector": r["sector"], "last_bar": m.index[-1].strftime("%Y-%m"), **rate(m)})
    out = pd.DataFrame(rows)
    out.to_csv(OUT, index=False)
    print(f"rated {len(out)} of {len(u)} ({repaired} with unit or split repair) -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
