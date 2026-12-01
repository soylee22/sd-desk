"""Score 60/40 designs on separate time blocks and test the best against noise.

A design is one stock class, one bond class and one rebalance rule, at a fixed stock weight.
A class return is the equal-weight mean of the clean funds in that class each month,
so one bad fund cannot decide a class score.

Method:
1. Split the months into separate 3-year blocks. Compute each design's Sharpe ratio in each block.
2. Rank the designs inside each block (percentile, 100 = best). Score = mean percentile over the blocks.
   A design needs data for at least 4 blocks to get a score.
3. Check persistence: rank correlation of the score from the first half of the blocks with the second half.
4. Test the top designs against a plain baseline with a block bootstrap of the Sharpe difference.
   Bonferroni correction for the number of designs tested.

Usage: python3 research/etf_grid_score.py <t212 dir> <cash csv (FRED UK 3m)> [weight]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

BLOCKS = [("2010", "2012"), ("2013", "2015"), ("2016", "2018"), ("2019", "2021"), ("2022", "2024"), ("2025", "2026")]
RULES = ["annual", "monthly", "never", "band 10pp"]
COST = 0.0005
BASE = ("Developed", "UK gilts all", "annual")  # plain UK 60/40 with data from 2010


def run(rs: np.ndarray, rb: np.ndarray, months: np.ndarray, w: float, rule: str) -> np.ndarray:
    vs, vb, out = w, 1.0 - w, np.empty(len(rs))
    for i, (a, b, m) in enumerate(zip(rs, rb, months)):
        t0 = vs + vb
        vs, vb = vs * (1 + a), vb * (1 + b)
        tot = vs + vb
        do = (rule == "monthly" or (rule == "quarterly" and m in (3, 6, 9, 12)) or (rule == "half-yearly" and m in (6, 12))
              or (rule == "annual" and m == 12)
              or (rule.startswith("band") and abs(vs / tot - w) > float(rule.split()[1][:-2]) / 100))
        if do and 0 < w < 1:
            tot -= COST * 2 * abs(vs - w * tot)
            vs, vb = w * tot, (1 - w) * tot
        out[i] = tot / t0 - 1
    return out


def sharpe(r: pd.Series, cash: pd.Series) -> float:
    ex = r - cash.reindex(r.index) / 12
    return ex.mean() / ex.std() * np.sqrt(12)


def boot_p(a: pd.Series, b: pd.Series, cash: pd.Series, n: int = 4000, block: int = 12, seed: int = 0) -> float:
    """One-sided p-value that Sharpe(a) > Sharpe(b), circular block bootstrap of the paired months."""
    ex = pd.concat([a, b], axis=1).dropna().sub(cash.reindex(a.index) / 12, axis=0).values
    T = len(ex)
    obs = ex[:, 0].mean() / ex[:, 0].std() - ex[:, 1].mean() / ex[:, 1].std()
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, T, size=(n, int(np.ceil(T / block))))
    idx = ((starts[:, :, None] + np.arange(block)) % T).reshape(n, -1)[:, :T]
    x = ex[idx]
    d = x[:, :, 0].mean(1) / x[:, :, 0].std(1) - x[:, :, 1].mean(1) / x[:, :, 1].std(1)
    return float(((d - d.mean()) >= obs).mean())  # centred: null of no difference


def main() -> None:
    d = Path(sys.argv[1])
    w = float(sys.argv[3]) if len(sys.argv) > 3 else 0.6
    R = pd.read_csv(d / "monthly_gbp.csv", index_col=0, parse_dates=True).loc["2010-01":"2026-10"]
    meta = pd.read_csv(d / "classes.csv")
    meta = meta[meta["ok"]].set_index("code")
    cash = pd.to_numeric(pd.read_csv(sys.argv[2], index_col=0, parse_dates=True).iloc[:, 0], errors="coerce").dropna() / 100
    cash.index = cash.index + pd.offsets.MonthEnd(0)
    cash = cash.reindex(cash.index.union(R.index)).ffill().reindex(R.index)

    key = meta["cls"] + np.where(meta["sleeve"] == "eq", np.where(meta["hedged"], " [GBP hedged]", ""),
                                 np.where(meta["hedged"], "", " [unhedged]"))
    cls = {}
    for (sleeve, k), codes in key.groupby([meta["sleeve"], key]).groups.items():
        cols = [c for c in codes if c in R]
        s = R[cols].mean(axis=1, skipna=True)
        s[R[cols].notna().sum(axis=1) == 0] = np.nan
        cls[(sleeve, k)] = (s, len(cols))
    eqs = {k: v for (sl, k), v in cls.items() if sl == "eq"}
    bds = {k: v for (sl, k), v in cls.items() if sl == "bd"}

    series, info = {}, {}
    for ek, (es, ne) in eqs.items():
        for bk, (bs, nb) in bds.items():
            both = pd.concat([es, bs], axis=1).dropna()
            if len(both) < 36:
                continue
            for rule in RULES:
                r = run(both.iloc[:, 0].values, both.iloc[:, 1].values, both.index.month.values, w, rule)
                series[(ek, bk, rule)] = pd.Series(r, index=both.index)
                info[(ek, bk, rule)] = (ne, nb)

    # Per-block Sharpe and within-block percentile rank
    rows = {}
    for a, b in BLOCKS:
        col = {}
        for k, r in series.items():
            rr = r.loc[a:b]
            if len(rr) >= 0.9 * len(cash.loc[a:b]):
                col[k] = sharpe(rr, cash)
        rows[f"{a}-{b[2:]}"] = pd.Series(col)
    sh = pd.DataFrame(rows)
    pct = sh.rank(pct=True) * 100
    nblk = pct.notna().sum(axis=1)
    ok = nblk >= 4
    sc = pd.DataFrame({"score": pct[ok].mean(axis=1), "worst_blk": pct[ok].min(axis=1), "blocks": nblk[ok]})
    full = {k: series[k] for k in sc.index}
    sc["CAGR"] = [((1 + r).prod() ** (12 / len(r)) - 1) * 100 for r in full.values()]
    sc["Sharpe"] = [sharpe(r, cash) for r in full.values()]
    sc["maxDD"] = [((1 + r).cumprod() / (1 + r).cumprod().cummax() - 1).min() * 100 for r in full.values()]
    sc["y2022"] = [((1 + r.loc["2022"]).prod() - 1) * 100 for r in full.values()]
    sc["from"] = [f"{r.index[0]:%Y-%m}" for r in full.values()]
    sc["funds"] = [f"{info[k][0]}+{info[k][1]}" for k in sc.index]
    sc = sc.sort_values("score", ascending=False)
    sc.to_csv(d / f"score_w{int(w * 100)}.csv")

    print(f"Stock weight {w:.0%}. {len(series)} designs built, {len(sc)} with data for 4+ of {len(BLOCKS)} blocks.")
    print("Score = mean within-block Sharpe percentile (100 = best in every block).\n")
    print("Block Sharpe percentiles, top 15:")
    show = pct.loc[sc.index[:15]].round(0)
    show.index = [" | ".join(k) for k in show.index]
    print(show.to_string())
    print("\nTop 15, full-period stats:")
    t = sc.head(15).copy()
    t.index = [" | ".join(k) for k in t.index]
    print(t.round(2).to_string())

    # Effect of each single choice on the score, others averaged
    print("\nMean score by choice:")
    s2 = sc.reset_index().rename(columns={"level_0": "eq", "level_1": "bd", "level_2": "rule"})
    for c in ("rule", "eq"):
        print(s2.groupby(c)["score"].agg(["mean", "count"]).round(1).sort_values("mean", ascending=False).to_string(), "\n")
    print(s2[s2.rule == "annual"].groupby("bd")["score"].mean().round(1).sort_values(ascending=False).to_string())

    # Persistence: blocks 1-3 vs 4-6, designs with data in all six
    allb = pct.dropna()
    h1, h2 = allb.iloc[:, :3].mean(axis=1), allb.iloc[:, 3:].mean(axis=1)
    print(f"\nPersistence, {len(allb)} designs with all 6 blocks: rank corr of 2010-18 score vs 2019-26 score = "
          f"{h1.corr(h2, method='spearman'):+.2f}")
    top = h1.sort_values(ascending=False)
    q = len(top) // 5
    print(f"  Top fifth on 2010-18 scored {h2[top.index[:q]].mean():.0f} on 2019-26. Bottom fifth scored {h2[top.index[-q:]].mean():.0f}.")

    # Noise test: top 10 vs baseline, same months
    base = series[BASE]
    print(f"\nBootstrap test vs baseline {' | '.join(BASE)} (12-month blocks, 4000 draws). "
          f"Bonferroni correction over {len(sc)} designs.")
    rows = []
    for k in sc.index[:10]:
        r = series[k]
        common = r.index.intersection(base.index)
        p = boot_p(r.loc[common], base.loc[common], cash)
        rows.append({"design": " | ".join(k), "months": len(common),
                     "dSharpe": sharpe(r.loc[common], cash) - sharpe(base.loc[common], cash),
                     "dCAGR_pp": (((1 + r.loc[common]).prod() / (1 + base.loc[common]).prod()) ** (12 / len(common)) - 1) * 100,
                     "p_raw": p, "p_bonf": min(1.0, p * len(sc))})
    print(pd.DataFrame(rows).round(3).to_string(index=False))


if __name__ == "__main__":
    main()
