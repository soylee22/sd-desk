"""Grid backtest of stock/bond ETF pairs on real Trading 212 ETFs (GBP, monthly).

Dimensions: stock ETF x bond ETF x stock weight x rebalance rule, inside fixed windows.
Each window uses only the funds with data for the whole window, so all combinations in a window are comparable.
Trading cost: 0.05% of the amount traded at each rebalance. Fund fees are inside the prices.

Usage: python3 research/etf_grid.py <t212 dir> <cash csv (FRED UK 3m)>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

WINDOWS = {
    "2010-2026": ("2010-01", "2026-10"),
    "2013-2026": ("2013-01", "2026-10"),
    "2018-2026": ("2018-08", "2026-10"),
    "2020-2026": ("2020-04", "2026-10"),
}
WEIGHTS = [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
RULES = ["never", "monthly", "quarterly", "half-yearly", "annual", "band 5pp", "band 10pp"]
COST = 0.0005


def simulate(re_: np.ndarray, rb: np.ndarray, w: float, rule: str, months: np.ndarray) -> np.ndarray:
    """re_: T x Ne, rb: T x Nb. Returns T x Ne x Nb monthly portfolio returns."""
    T, ne = re_.shape
    nb = rb.shape[1]
    vs = np.full((ne, nb), w)
    vb = np.full((ne, nb), 1.0 - w)
    out = np.empty((T, ne, nb))
    for t in range(T):
        tot0 = vs + vb
        vs = vs * (1.0 + re_[t])[:, None]
        vb = vb * (1.0 + rb[t])[None, :]
        tot = vs + vb
        out[t] = tot / tot0 - 1.0
        m = months[t]
        if rule == "monthly":
            do = np.ones_like(tot, dtype=bool)
        elif rule == "quarterly":
            do = np.full_like(tot, m in (3, 6, 9, 12), dtype=bool)
        elif rule == "half-yearly":
            do = np.full_like(tot, m in (6, 12), dtype=bool)
        elif rule == "annual":
            do = np.full_like(tot, m == 12, dtype=bool)
        elif rule.startswith("band"):
            band = float(rule.split()[1][:-2]) / 100.0
            do = np.abs(vs / tot - w) > band
        else:
            do = np.zeros_like(tot, dtype=bool)
        if do.any() and 0.0 < w < 1.0:
            traded = np.abs(vs - w * tot)
            new_tot = tot - COST * 2.0 * traded  # cost on the amount sold plus the amount bought
            new_tot = np.where(do, new_tot, tot)
            out[t] = np.where(do, new_tot / tot0 - 1.0, out[t])
            vs = np.where(do, w * new_tot, vs)
            vb = np.where(do, (1.0 - w) * new_tot, vb)
    return out


def metrics(r: np.ndarray, cash: np.ndarray, idx: pd.DatetimeIndex) -> dict[str, np.ndarray]:
    T = r.shape[0]
    wealth = np.cumprod(1.0 + r, axis=0)
    cagr = wealth[-1] ** (12.0 / T) - 1.0
    ex = r - cash[:, None, None] / 12.0
    sharpe = ex.mean(0) / ex.std(0) * np.sqrt(12)
    dd = (wealth / np.maximum.accumulate(wealth, axis=0) - 1.0).min(0)
    vol = r.std(0) * np.sqrt(12)
    y22 = (idx.year == 2022)
    r22 = np.prod(1.0 + r[y22], axis=0) - 1.0 if y22.any() else np.full(r.shape[1:], np.nan)
    half = T // 2
    c1 = np.prod(1.0 + r[:half], axis=0) ** (12.0 / half) - 1.0
    c2 = np.prod(1.0 + r[half:], axis=0) ** (12.0 / (T - half)) - 1.0
    return {"cagr": cagr, "vol": vol, "sharpe": sharpe, "maxdd": dd, "y2022": r22, "cagr_h1": c1, "cagr_h2": c2}


def main() -> None:
    d = Path(sys.argv[1])
    R = pd.read_csv(d / "monthly_gbp.csv", index_col=0, parse_dates=True)
    meta = pd.read_csv(d / "classes.csv")
    meta = meta[meta["ok"]].set_index("code")
    cash = pd.read_csv(sys.argv[2], index_col=0, parse_dates=True).iloc[:, 0]
    cash = pd.to_numeric(cash, errors="coerce").dropna() / 100.0
    cash.index = cash.index + pd.offsets.MonthEnd(0)

    frames = []
    for wname, (a, b) in WINDOWS.items():
        sub = R.loc[a:b]
        full = [c for c in meta.index if c in sub and sub[c].notna().all()]
        eqs = [c for c in full if meta.loc[c, "sleeve"] == "eq"]
        bds = [c for c in full if meta.loc[c, "sleeve"] == "bd"]
        idx = sub.index
        cs = cash.reindex(cash.index.union(idx)).ffill().reindex(idx).values
        print(f"{wname}: {len(idx)} months, {len(eqs)} stock ETFs, {len(bds)} bond ETFs, "
              f"{len(eqs)*len(bds)*len(WEIGHTS)*len(RULES):,} combinations")
        re_ = sub[eqs].values
        rb = sub[bds].values
        for w in WEIGHTS:
            for rule in (RULES if 0 < w < 1 else ["never"]):
                m = metrics(simulate(re_, rb, w, rule, idx.month.values), cs, idx)
                E, B = np.meshgrid(eqs, bds, indexing="ij")
                df = pd.DataFrame({k: v.ravel() for k, v in m.items()})
                df["eq"], df["bd"] = E.ravel(), B.ravel()
                df["w"], df["rule"], df["window"] = w, rule, wname
                frames.append(df)
    out = pd.concat(frames, ignore_index=True)
    em = meta[["cls", "hedged"]].rename(columns={"cls": "eq_cls", "hedged": "eq_hedged"})
    bm = meta[["cls", "region", "dur", "hedged"]].rename(columns={"cls": "bd_cls", "hedged": "bd_hedged"})
    out = out.join(em, on="eq").join(bm, on="bd")
    out.to_parquet(d / "grid.parquet")
    print(f"total rows {len(out):,}")


if __name__ == "__main__":
    main()
