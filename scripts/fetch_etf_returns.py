"""Trailing returns for every ETF on Trading 212, in GBP with dividends reinvested.

Source: the justETF performance-chart API (GBP, total return, daily, from launch), one call per ISIN.
Universe: universes/t212_etfs.json (one row per ISIN, rebuilt daily by scripts/build_fund_universes.py).

For each fund the script calculates:
  r1, r2, r3, r5, r10, r15  annualised return over the trailing 1, 2, 3, 5, 10 and 15 years to the
                            fund's last price. The value is null if the fund has less history.
  rmax                      annualised return since the first justETF price
  mdd                       worst peak-to-trough fall since the first justETF price, %

Data errors: early justETF history has one-day spikes and unit changes. The script sets a daily move to
zero when it is larger than 25% (75% for leveraged, inverse and crypto funds, which can move that much).

Output: public/data/etf_returns.json (column list plus one array per fund) and
public/data/etf_returns_status.json (dates and counts for the Data status panel).

Usage:
  python scripts/fetch_etf_returns.py                       fetch every ISIN, write the JSON
  python scripts/fetch_etf_returns.py --cache FILE.parquet  also keep the daily series in FILE
  python scripts/fetch_etf_returns.py --cache FILE.parquet --resume
                                                            fetch only ISINs that FILE lacks or that are
                                                            more than 3 days old
  python scripts/fetch_etf_returns.py --cache FILE.parquet --offline
                                                            rebuild the JSON from FILE, fetch nothing
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_fund_universes import classify  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
UNIVERSE = ROOT / "universes" / "t212_etfs.json"
OUT = ROOT / "public" / "data" / "etf_returns.json"
STATUS = ROOT / "public" / "data" / "etf_returns_status.json"
API = ("https://www.justetf.com/api/etfs/{}/performance-chart?locale=en&currency=GBP"
       "&valuesType=MARKET_VALUE&reduceData=false&includeDividends=true")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130 Safari/537.36"}
YEARS = [1, 2, 3, 5, 10, 15]
WIDE_SECTORS = {"Leveraged / inverse", "Crypto"}
# Funds whose justETF history starts with another fund's prices (a merger or a reused ISIN).
# The script drops prices before the date. Check on 8 Dec 2026: for each fund with 5+ years of prices,
# the closest match over 2025-26 (weekly correlation above 0.97) was compared over 2014-22.
# Amundi Gold Miners was the one fund whose early prices did not follow its match (0.23).
HISTORY_START = {
    "LU2611731824": "2024-01-01",  # Amundi Gold Miners (CD91): tracks VanEck Gold Miners only from Q1 2024
}
# justETF's load balancer answers HTTP 429 after about 700 calls at 8 a second, and the block lasts
# minutes. One worker with a 0.6 s pause makes about 1.3 calls a second (about 48 minutes for 3,700
# funds). A 429 stops every worker for 90 s, then longer at each repeat (see fetch_one).
WORKERS = 1
PAUSE = 0.6

_local = threading.local()
_gate = threading.Lock()
_pause_until = [0.0]


def session() -> requests.Session:
    if not hasattr(_local, "s"):
        _local.s = requests.Session()
        _local.s.headers.update(UA)
    return _local.s


def wait_gate() -> None:
    while True:
        with _gate:
            delay = _pause_until[0] - time.time()
        if delay <= 0:
            return
        time.sleep(min(delay, 5))


def fetch_one(isin: str) -> pd.Series | None:
    errors = limited = 0
    while errors < 4 and limited < 8:
        wait_gate()
        try:
            r = session().get(API.format(isin), timeout=30)
            if r.status_code == 404:
                return None
            if r.status_code == 429:
                limited += 1
                with _gate:
                    if _pause_until[0] < time.time():
                        print(f"HTTP 429 from justETF, all workers pause {90 * limited} s", flush=True)
                    _pause_until[0] = max(_pause_until[0], time.time() + 90 * limited)
                continue
            r.raise_for_status()
            pts = r.json().get("series") or []
            ser = pd.Series({p["date"]: p["value"]["raw"] for p in pts}, dtype=float)
            ser.index = pd.to_datetime(ser.index)
            time.sleep(PAUSE)
            return ser.sort_index()
        except Exception:
            errors += 1
            time.sleep(3 * errors)
            _local.s = requests.Session()
            _local.s.headers.update(UA)
    return None


def clean(px: pd.Series, limit: float) -> pd.Series:
    """Rebuild the price index with daily moves above the limit set to zero."""
    px = px.dropna()
    px = px[px > 0]
    if len(px) < 2:
        return px
    r = px.pct_change().fillna(0.0)
    r[r.abs() > limit] = 0.0
    return px.iloc[0] * (1 + r).cumprod()


def stats(px: pd.Series) -> dict:
    end = px.index[-1]
    first = px.index[0]
    out = {}
    for n in YEARS:
        start = end - pd.DateOffset(years=n)
        if first > start + pd.Timedelta(days=7):
            out[f"r{n}"] = None
            continue
        p0 = px.asof(start) if first <= start else px.iloc[0]
        out[f"r{n}"] = round(((px.iloc[-1] / p0) ** (1 / n) - 1) * 100, 1)
    yrs = (end - first).days / 365.25
    out["rmax"] = round(((px.iloc[-1] / px.iloc[0]) ** (1 / yrs) - 1) * 100, 1) if yrs >= 1 else None
    out["mdd"] = round(float((px / px.cummax() - 1).min()) * 100, 1)
    return out


def short_ticker(row: dict) -> str:
    t = row.get("ticker") or ""
    return t.split(".")[0] if t else row.get("t212", "").split("_")[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, help="parquet file for the daily series")
    ap.add_argument("--resume", action="store_true", help="fetch only ISINs the cache lacks or has stale")
    ap.add_argument("--limit", type=int, default=0, help="fetch only the first N ISINs (test run)")
    ap.add_argument("--offline", action="store_true", help="use only the cache, fetch nothing")
    args = ap.parse_args()

    funds = json.loads(UNIVERSE.read_text(encoding="utf-8"))
    for f in funds:
        f["sector"] = classify(f["name"])  # the newest rules, before the next universe rebuild
    if args.limit:
        funds = funds[: args.limit]
    isins = [f["isin"] for f in funds]

    have = pd.DataFrame()
    if args.cache and args.cache.exists():
        have = pd.read_parquet(args.cache)
    series: dict[str, pd.Series] = {}
    need = isins
    if args.offline:
        series = {i: have[i].dropna() for i in isins if i in have.columns}
        need = []
    elif args.resume and not have.empty:
        fresh = pd.Timestamp.today().normalize() - pd.Timedelta(days=3)
        last = have.apply(lambda c: c.last_valid_index())
        ok = [i for i in isins if i in have.columns and last[i] is not None and last[i] >= fresh]
        series = {i: have[i].dropna() for i in ok}
        need = [i for i in isins if i not in series]
    print(f"{len(funds)} funds, {len(series)} from cache, {len(need)} to fetch", flush=True)

    t0 = time.time()
    failed = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futs = {pool.submit(fetch_one, i): i for i in need}
        for n, fut in enumerate(as_completed(futs), 1):
            isin = futs[fut]
            ser = fut.result()
            if ser is None or ser.empty:
                failed.append(isin)
            else:
                series[isin] = ser
            if n % 100 == 0 or n == len(need):
                rate = n / max(time.time() - t0, 1)
                print(f"fetched {n}/{len(need)}, {len(failed)} failed, {rate:.1f}/s", flush=True)
                if args.cache and n % 200 == 0:
                    pd.DataFrame(series).to_parquet(args.cache)

    if args.cache and need:
        pd.DataFrame(series).to_parquet(args.cache)

    if len(series) < 0.8 * len(funds):
        print(f"ERROR: only {len(series)} of {len(funds)} funds returned prices", file=sys.stderr)
        return 1

    latest = max(s.index[-1] for s in series.values())
    cols = ["ticker", "t212", "isin", "name", "sector", "ccy", "since", "end",
            *[f"r{n}" for n in YEARS], "rmax", "mdd"]
    rows = []
    for f in funds:
        px = series.get(f["isin"])
        if px is None:
            continue
        if f["isin"] in HISTORY_START:
            px = px[px.index >= pd.Timestamp(HISTORY_START[f["isin"]])]
        px = clean(px, 0.75 if f["sector"] in WIDE_SECTORS else 0.25)
        if len(px) < 30 or px.index[-1] < latest - pd.Timedelta(days=14):
            continue
        s = stats(px)
        if s["r1"] is None:
            continue
        rows.append([short_ticker(f), f["t212"], f["isin"], f["name"], f["sector"], f["currency"],
                     px.index[0].strftime("%Y-%m"), px.index[-1].strftime("%Y-%m-%d"),
                     *[s[f"r{n}"] for n in YEARS], s["rmax"], s["mdd"]])

    for r in rows:
        for k, v in enumerate(r):
            if isinstance(v, float) and not math.isfinite(v):
                r[k] = None
    doc = {
        "asof": latest.strftime("%Y-%m-%d"),
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
        "source": "justETF performance chart, GBP, dividends reinvested",
        "universe": len(funds),
        "fetched": len(series),
        "cols": cols,
        "rows": rows,
    }
    OUT.write_text(json.dumps(doc, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    STATUS.write_text(json.dumps({k: doc[k] for k in ("asof", "generated", "universe", "fetched")} | {"rows": len(rows)}),
                      encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(rows)} funds with 1y+ history, as of {doc['asof']}, "
          f"{OUT.stat().st_size / 1e6:.2f} MB, {len(failed)} failed, {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
