"""Summarise grid.parquet: effect of each choice, holding the others fixed.

Usage: python3 research/etf_grid_report.py <t212 dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

pd.set_option("display.width", 250)
pd.set_option("display.max_rows", 200)


def pct(df: pd.DataFrame, cols=("cagr", "vol", "maxdd", "y2022", "cagr_h1", "cagr_h2")) -> pd.DataFrame:
    df = df.copy()
    for c in cols:
        if c in df:
            df[c] = (df[c] * 100).round(2)
    if "sharpe" in df:
        df["sharpe"] = df["sharpe"].round(2)
    return df


def main() -> None:
    d = Path(sys.argv[1])
    g = pd.read_parquet(d / "grid.parquet")
    R = pd.read_csv(d / "monthly_gbp.csv", index_col=0, parse_dates=True)
    meta = pd.read_csv(d / "classes.csv").set_index("code")
    g["bd_key"] = g["bd_cls"] + np.where(g["bd_hedged"], "", " [unhedged]")
    g["eq_key"] = g["eq_cls"] + np.where(g["eq_hedged"], " [GBP hedged]", "")

    print("=" * 100, "\n1. REBALANCE RULE: change vs annual rebalance, same pair and weight (mean over all pairs, 30-90% stocks)")
    base = g[g.rule == "annual"].set_index(["window", "eq", "bd", "w"])
    rows = []
    for rule in ["never", "monthly", "quarterly", "half-yearly", "band 5pp", "band 10pp"]:
        x = g[g.rule == rule].set_index(["window", "eq", "bd", "w"])
        j = x.join(base, rsuffix="_b", how="inner")
        for wn, jj in j.groupby(level="window"):
            rows.append({"rule": rule, "window": wn,
                         "dCAGR_pp": (jj.cagr - jj.cagr_b).mean() * 100,
                         "dSharpe": (jj.sharpe - jj.sharpe_b).mean(),
                         "dMaxDD_pp": (jj.maxdd - jj.maxdd_b).mean() * 100,
                         "CAGR_better_%": (jj.cagr > jj.cagr_b).mean() * 100})
    t = pd.DataFrame(rows).pivot(index="rule", columns="window")
    print(t.round(2).to_string())

    print("=" * 100, "\n2. STOCK WEIGHT: mean over all pairs, annual rebalance")
    x = g[(g.rule == "annual") | (g.w == 1.0)]
    t = x.groupby(["window", "w"])[["cagr", "vol", "maxdd", "sharpe", "y2022"]].mean().reset_index()
    print(pct(t).pivot(index="w", columns="window", values=["cagr", "maxdd", "sharpe"]).to_string())

    print("=" * 100, "\n3. STOCK ETF: 60/40, annual, mean over bond ETFs")
    x = g[(g.rule == "annual") & (g.w == 0.6)]
    t = x.groupby(["window", "eq_key", "eq"])[["cagr", "maxdd", "sharpe"]].mean().reset_index()
    print(pct(t).sort_values(["window", "eq_key", "cagr"]).to_string(index=False))
    print("\nStock ETFs alone (100%):")
    x = g[g.w == 1.0].groupby(["window", "eq_key", "eq"])[["cagr", "vol", "maxdd"]].first().reset_index()
    print(pct(x).sort_values(["window", "cagr"]).to_string(index=False))

    print("=" * 100, "\n4. BOND CHOICE: 60/40, annual, mean over stock ETFs and over funds in each class")
    x = g[(g.rule == "annual") & (g.w == 0.6)]
    for wn in ["2013-2026", "2018-2026", "2020-2026", "2010-2026"]:
        xx = x[x.window == wn]
        t = xx.groupby(["bd_key", "dur"]).agg(n=("bd", "nunique"), cagr=("cagr", "mean"), maxdd=("maxdd", "mean"),
                                              sharpe=("sharpe", "mean"), y2022=("y2022", "mean"),
                                              cagr_h1=("cagr_h1", "mean"), cagr_h2=("cagr_h2", "mean")).reset_index()
        t = pct(t).sort_values("sharpe", ascending=False)
        eq100 = g[(g.window == wn) & (g.w == 1.0)][["cagr", "maxdd", "sharpe", "y2022"]].mean()
        print(f"\n{wn}   (100% stocks: CAGR {eq100.cagr*100:.2f}, maxDD {eq100.maxdd*100:.1f}, Sharpe {eq100.sharpe:.2f}, 2022 {eq100.y2022*100:.1f})")
        print(t.to_string(index=False))

    print("=" * 100, "\n5. BOND ETFs alone, per window: CAGR, vol, maxDD, corr with stocks (SWDA or VWRL)")
    for wn, (a, b) in {"2013-2026": ("2013-01", "2026-10"), "2018-2026": ("2018-08", "2026-10")}.items():
        sub = R.loc[a:b]
        eqref = sub["SWDA"] if "SWDA" in sub else sub["VWRL"]
        bds = [c for c in sub if c in meta.index and meta.loc[c, "ok"] and meta.loc[c, "sleeve"] == "bd" and sub[c].notna().all()]
        rows = []
        for c in bds:
            r = sub[c]
            w = (1 + r).cumprod()
            rows.append({"code": c, "class": meta.loc[c, "cls"] + ("" if meta.loc[c, "hedged"] else " [unhedged]"),
                         "cagr": w.iloc[-1] ** (12 / len(r)) - 1, "vol": r.std() * np.sqrt(12),
                         "maxdd": (w / w.cummax() - 1).min(), "corr_eq": r.corr(eqref),
                         "y2022": (1 + r.loc["2022"]).prod() - 1})
        t = pct(pd.DataFrame(rows)).sort_values("cagr", ascending=False)
        t["corr_eq"] = t["corr_eq"].round(2)
        print(f"\n{wn}")
        print(t.to_string(index=False))

    print("=" * 100, "\n6. HEDGED vs UNHEDGED, same bond class, 60/40 annual (mean)")
    x = g[(g.rule == "annual") & (g.w == 0.6)]
    t = x.groupby(["window", "bd_cls", "bd_hedged"])[["cagr", "maxdd", "sharpe"]].mean().unstack("bd_hedged").dropna()
    t.columns = [f"{a}_{'hedged' if b else 'unhedged'}" for a, b in t.columns]
    for c in t.columns:
        if not c.startswith("sharpe"):
            t[c] = t[c] * 100
    print(t.round(2).to_string())

    print("=" * 100, "\n7. DO WINNERS PERSIST? 60/40 annual. Rank correlation of CAGR, first half vs second half of each window")
    for wn, xx in x.groupby("window"):
        by_bd = xx.groupby("bd")[["cagr_h1", "cagr_h2"]].mean()
        by_cls = xx.groupby("bd_key")[["cagr_h1", "cagr_h2"]].mean()
        top = by_bd.sort_values("cagr_h1", ascending=False)
        q = max(1, len(top) // 4)
        print(f"{wn}: bond funds rho {by_bd.corr(method='spearman').iloc[0,1]:+.2f} (n={len(by_bd)}), "
              f"bond classes rho {by_cls.corr(method='spearman').iloc[0,1]:+.2f} (n={len(by_cls)}); "
              f"top-quartile H1 funds then made {top.cagr_h2.iloc[:q].mean()*100:.2f}% in H2 vs bottom quartile {top.cagr_h2.iloc[-q:].mean()*100:.2f}%")

    print("=" * 100, "\n8. TOP 10 COMBINATIONS BY SHARPE, 2018-2026 (any weight, any rule)")
    xx = g[(g.window == "2018-2026") & (g.w < 1)].sort_values("sharpe", ascending=False).head(10)
    print(pct(xx[["eq", "bd", "bd_key", "w", "rule", "cagr", "maxdd", "sharpe", "cagr_h1", "cagr_h2"]]).to_string(index=False))


if __name__ == "__main__":
    main()
