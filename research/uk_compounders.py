#!/usr/bin/env python3
"""UK smooth compounder and momentum board: FTSE 100 + FTSE 250.

Uses the Momentum Board method (SecondBrain tools/momentum-audit/dashboard_build.py
and dashboard/docs/compounders.html) on UK names only, with fresh prices.

Per name:
- m12_1: return over the 12 months to 1 month ago. m1: last month return.
- k1/k3/k5: K-ratio (slope / standard error of log price on time) over 1, 3, 5 years.
  ks1/ks3/ks5 = K / sqrt(days), the textbook Kestner scale, comparable across windows.
- type: Firing (K5y >= 60 and K1y >= 20), Resting (K5y >= 60, K1y < 20),
  Cyclical (K1y >= 20, not durable), flat.
- k10..k30 and g10..g30: raw K and annualised trend growth (%/yr) over 10-30 years.
  Strict: a value only when the full window of history exists.
- score10/score20: absolute 0-100 compounder score. Growth against 30%/yr,
  steadiness (K per year) against 25, geometric mean with equal weight.
- cons20: consistency over the [10, 15, 20] year ladder = mean(K/yr) - SD(K/yr).
- s2: Minervini Stage-2 template. vs50/vs150/vs200: % above each moving average.

Data guard: a one-day move above 4.5x either way is a unit glitch or an unadjusted
split. The script sets that day's return to zero and rebuilds the history
backwards from the latest price. glitches = the number of days it zeroed.

Outputs research/data/uk_compounders.csv.
Usage: python3 research/uk_compounders.py [--refresh]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "research" / "data" / "uk_prices_long.parquet"
VCACHE = ROOT / "research" / "data" / "uk_volumes_long.parquet"
OUT_CSV = ROOT / "research" / "data" / "uk_compounders.csv"
KWINS = {10: 2520, 15: 3780, 20: 5040, 25: 6300, 30: 7560}
GCAP, KCAP, WG = 30.0, 25.0, 0.5


def universe() -> pd.DataFrame:
    aic = {t["ticker"] for t in json.loads((ROOT / "universes/uk_investment_trusts.json").read_text())}
    parts = []
    for idx, f in [("FTSE 100", "ftse100.json"), ("FTSE 250", "ftse250.json")]:
        d = pd.DataFrame(json.loads((ROOT / "universes" / f).read_text()))
        d["index"] = idx
        parts.append(d[["ticker", "name", "sector", "index"]])
    u = pd.concat(parts, ignore_index=True)
    u["ticker"] = u["ticker"].replace({"BTA.L": "BT-A.L"})
    u = u.drop_duplicates("ticker")
    u["is_trust"] = u["ticker"].isin(aic)
    return u.reset_index(drop=True)


def download(tickers: list[str], refresh: bool) -> tuple[pd.DataFrame, pd.DataFrame]:
    if CACHE.exists() and VCACHE.exists() and not refresh:
        return pd.read_parquet(CACHE), pd.read_parquet(VCACHE)
    cs, vs = [], []
    for i in range(0, len(tickers), 100):
        b = tickers[i:i + 100]
        print(f"  prices {i}-{i + len(b)}/{len(tickers)}", flush=True)
        d = yf.download(b, start="1970-01-01", auto_adjust=True, progress=False,
                        threads=True, group_by="column")
        cs.append(d["Close"])
        vs.append(d["Volume"])
    c, v = pd.concat(cs, axis=1), pd.concat(vs, axis=1)
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    c.to_parquet(CACHE)
    v.to_parquet(VCACHE)
    return c, v


def clean(p: pd.Series) -> tuple[pd.Series, int]:
    p = p.dropna()
    p = p[p > 0]
    lr = np.log(p).diff().fillna(0.0)
    bad = lr.abs() > np.log(4.5)
    lr[bad] = 0.0
    lp = lr.cumsum()
    return np.exp(lp - lp.iloc[-1] + np.log(p.iloc[-1])), int(bad.sum())


def trend_kg(p: pd.Series, n: int) -> tuple[float, float]:
    if len(p) < n:
        return np.nan, np.nan
    y = np.log(p.tail(n).values)
    x = np.arange(n)
    sxx = ((x - x.mean()) ** 2).sum()
    slope = ((x - x.mean()) * (y - y.mean())).sum() / sxx
    resid = y - (y.mean() + slope * (x - x.mean()))
    se = np.sqrt((resid ** 2).sum() / (n - 2)) / np.sqrt(sxx)
    k = slope / se if se > 0 else np.nan
    return k, (np.exp(slope * 252) - 1) * 100


def ret(p: pd.Series, recent: int, past: int) -> float:
    return (p.iloc[-1 - recent] / p.iloc[-1 - past] - 1) * 100 if len(p) > past else np.nan


def score(g: float, k: float, years: int) -> float:
    if np.isnan(g) or np.isnan(k):
        return np.nan
    ng = min(max(g / GCAP, 0), 1)
    nk = min(max(k / years / KCAP, 0), 1)
    return round(ng ** WG * nk ** (1 - WG) * 100)


def row(u: pd.Series, p: pd.Series, v: pd.Series) -> dict:
    p, glitches = clean(p)
    px = p.iloc[-1]
    sma = {n: p.tail(n).mean() if len(p) >= n else np.nan for n in (50, 150, 200)}
    hi, lo = p.tail(252).max(), p.tail(252).min()
    j = p.index.intersection(v.dropna().index)
    rec = {
        "ticker": u.ticker, "name": u["name"], "sector": u.sector, "index": u["index"],
        "is_trust": u.is_trust, "hist_y": round(len(p) / 252, 1), "glitches": glitches,
        "m12_1": ret(p, 21, 252), "m1": ret(p, 0, 21),
        "adv_gbp_m": (p.loc[j] * v.loc[j]).tail(63).mean() / 100 / 1e6 if len(j) > 30 else np.nan,
        "h52": (px / hi - 1) * 100,
    }
    for n in (50, 150, 200):
        rec[f"vs{n}"] = (px / sma[n] - 1) * 100
    for lab, n in (("1", 252), ("3", 756), ("5", 1260)):
        k, _ = trend_kg(p, n)
        rec[f"k{lab}"], rec[f"ks{lab}"] = k, k / np.sqrt(n)
    rec["s2"] = bool(px > sma[150] > sma[200] and sma[50] > sma[150] and px > sma[50]
                     and px >= 1.3 * lo and px >= 0.75 * hi)
    k1, k5 = rec["k1"], rec["k5"]
    rec["type"] = ("Firing" if k5 >= 60 and k1 >= 20 else "Resting" if k5 >= 60
                   else "Cyclical" if k1 >= 20 else "flat")
    for w, n in KWINS.items():
        rec[f"k{w}"], rec[f"g{w}"] = trend_kg(p, n)
    rec["score10"] = score(rec["g10"], rec["k10"], 10)
    rec["score20"] = score(rec["g20"], rec["k20"], 20)
    ladder = [rec[f"k{w}"] / w for w in (10, 15, 20)]
    rec["cons20"] = np.mean(ladder) - np.std(ladder) if not np.isnan(ladder).any() else np.nan
    return rec


def main() -> None:
    u = universe()
    c, v = download(u.ticker.tolist(), "--refresh" in sys.argv)
    recs = [row(x, c[x.ticker], v[x.ticker]) for _, x in u.iterrows()
            if x.ticker in c.columns and c[x.ticker].dropna().shape[0] >= 260]
    df = pd.DataFrame(recs).sort_values("m12_1", ascending=False)
    df.insert(0, "as_of", c.index[-1].date().isoformat())
    df.to_csv(OUT_CSV, index=False, float_format="%.2f")
    print(f"as of {c.index[-1].date()}: {len(df)} of {len(u)} names scored, "
          f"{int((df.glitches > 0).sum())} with glitch days zeroed")
    print(f"wrote {OUT_CSV}")


if __name__ == "__main__":
    main()
