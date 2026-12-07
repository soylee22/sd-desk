"""Score every equity index with real UK-listed ETFs as an extra sleeve next to the core.

Core: 65% S&P 500, 17.5% FTSE 100, 17.5% Japan, each the longest-running real ETF on
that index. Candidates: every justETF equity index with GBP 100m or more in total and a
fund at least 5 years old. Each index uses its longest-running real fund.

Returns: justETF performance-chart API, GBP, dividends reinvested (total return), daily,
from launch. No index or academic data.

Scores (monthly, over each candidate's own window from its launch):
- the candidate alone: return, volatility, correlation with the core
- core 90% + candidate 10%, monthly rebalance, minus core alone: change in return,
  volatility, Sharpe (cash = 0) and worst fall
- the same Sharpe change in each half of the window, to show whether it holds
- candidate return in the core's worst 10% of months, and in 2008 and 2022

Writes research/data/real_sleeves.csv. Fund histories cache in research/data/jetf_tr.parquet.
Usage: python3 research/real_sleeves.py
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

HERE = Path(__file__).parent
DATA = HERE / "data"
CACHE = DATA / "jetf_tr.parquet"
API = ("https://www.justetf.com/api/etfs/{}/performance-chart?locale=en&currency=GBP"
       "&valuesType=MARKET_VALUE&reduceData=false&includeDividends=true")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/130 Safari/537.36"}
CORE = {"S&P 500®": 0.65, "FTSE 100": 0.175, "MSCI Japan": 0.175}
END = "2026-11-30"


def universe() -> pd.DataFrame:
    d = pd.read_csv(DATA / "justetf_equity.csv").merge(pd.read_csv(DATA / "justetf_index.csv"), on="isin")
    bad = d["name"].str.contains(r"hedged|\bh[A-Z]{3}\b|Daily|Leverag|Short|2x|3x|-1x", case=False, regex=True)
    opts = d["strategy"].fillna("").str.contains("Buffer|Covered|Put")
    d = d[~bad & ~opts].copy()
    d["inceptionDate"] = pd.to_datetime(d["inceptionDate"])
    g = d.groupby("index").agg(total=("fund_size_gbp_m", "sum"), oldest=("inceptionDate", "min"))
    keep = g[(g.total >= 100) & (g.oldest <= pd.Timestamp("2021-11-30"))].index
    return d[d["index"].isin(keep)]


def fetch(isins: list[str]) -> pd.DataFrame:
    have = pd.read_parquet(CACHE) if CACHE.exists() else pd.DataFrame()
    need = [i for i in isins if i not in have.columns]
    s = requests.Session()
    s.headers.update(UA)
    got = {}
    for n, isin in enumerate(need, 1):
        for attempt in range(4):
            try:
                js = s.get(API.format(isin), timeout=30).json()
                ser = pd.Series({p["date"]: p["value"]["raw"] for p in js["series"]}, dtype=float)
                ser.index = pd.to_datetime(ser.index)
                got[isin] = ser
                break
            except Exception:
                time.sleep(3 * (attempt + 1))
                s = requests.Session()
                s.headers.update(UA)
        time.sleep(0.4)
        if n % 25 == 0 or n == len(need):
            have = pd.concat([have, pd.DataFrame(got)], axis=1)
            have.to_parquet(CACHE)
            got = {}
            print(f"fetched {n}/{len(need)}", flush=True)
    return have


def monthly(px: pd.Series) -> pd.Series:
    """Monthly returns. Daily moves over 25% are data errors in early justETF history: zeroed."""
    dly = px.dropna().pct_change()
    dly[dly.abs() > 0.25] = 0.0
    m = (1 + dly.fillna(0)).cumprod().resample("ME").last()
    r = m.pct_change().iloc[1:]
    return r[r.index > px.dropna().index[0] + pd.offsets.MonthEnd(1)][:END]


def ann(r: pd.Series) -> float:
    return ((1 + r).prod() ** (12 / len(r)) - 1) * 100


def vol(r: pd.Series) -> float:
    return r.std() * 12 ** .5 * 100


def sharpe(r: pd.Series) -> float:
    return r.mean() / r.std() * 12 ** .5


def maxdd(r: pd.Series) -> float:
    w = (1 + r).cumprod()
    return (w / w.cummax() - 1).min() * 100


def main():
    d = universe()
    # history fund: the oldest class with some size. buy fund: cheapest of GBP 100m+, else largest.
    hist = (d[d["fund_size_gbp_m"].fillna(0) >= 20].sort_values("inceptionDate")
            .groupby("index").head(1).set_index("index"))
    rest = d[~d["index"].isin(hist.index)].sort_values("inceptionDate").groupby("index").head(1).set_index("index")
    hist = pd.concat([hist, rest])
    srt = d.assign(big=d["fund_size_gbp_m"].fillna(0) >= 100).sort_values(
        ["big", "ter", "fund_size_gbp_m"], ascending=[False, True, False])
    buy = srt.groupby("index").head(1).set_index("index")
    print(f"{len(hist)} indexes, fetching their longest-running funds")
    px = fetch(sorted(set(hist["isin"])))
    R = {ix: monthly(px[i]) for ix, i in hist["isin"].items() if i in px and px[i].notna().sum() > 300}
    core = sum(R[k] * w for k, w in CORE.items()).dropna()
    print(f"core from {core.index[0]:%Y-%m}: {ann(core):.2f}%/yr, vol {vol(core):.2f}%")
    worst = core[core <= core.quantile(0.10)].index
    rows = []
    for ix, r in R.items():
        b = pd.concat([r, core], axis=1, keys=["c", "k"]).dropna()
        if len(b) < 60:
            continue
        c, k = b["c"], b["k"]
        mix = 0.9 * k + 0.1 * c
        half = len(b) // 2
        dsh = [sharpe(0.9 * k[s] + 0.1 * c[s]) - sharpe(k[s]) for s in (slice(0, half), slice(half, None))]
        cw = [t for t in worst if t in b.index]
        def yr(s, y):
            x = s[s.index.year == y]
            return ((1 + x).prod() - 1) * 100 if len(x) == 12 else np.nan
        h, bu = hist.loc[ix], buy.loc[ix]
        rows.append({
            "index": ix, "market": h["market"], "region": h["region"], "strategy": h["strategy"],
            "sector": h["sector"], "theme": h["theme"],
            "hist_fund": h["ticker"], "from": b.index[0].strftime("%Y-%m"), "years": round(len(b) / 12, 1),
            "buy": bu["ticker"], "buy_name": bu["name"], "buy_ter": bu["ter"],
            "buy_size": bu["fund_size_gbp_m"], "total_size": d.loc[d["index"] == ix, "fund_size_gbp_m"].sum(),
            "ret": ann(c), "core_ret": ann(k), "excess": ann(c) - ann(k), "vol": vol(c), "corr": c.corr(k),
            "d_ret": ann(mix) - ann(k), "d_vol": vol(mix) - vol(k), "d_sharpe": sharpe(mix) - sharpe(k),
            "d_dd": maxdd(mix) - maxdd(k), "d_sh_h1": dsh[0], "d_sh_h2": dsh[1],
            "crash": (c[cw].mean() - k[cw].mean()) * 100 if cw else np.nan, "crash_n": len(cw),
            "y2008": yr(c, 2008) - yr(k, 2008), "y2022": yr(c, 2022) - yr(k, 2022),
        })
    out = pd.DataFrame(rows).sort_values("d_sharpe", ascending=False)
    out.to_csv(DATA / "real_sleeves.csv", index=False)
    print(f"scored {len(out)} indexes -> {DATA / 'real_sleeves.csv'}")


if __name__ == "__main__":
    main()
