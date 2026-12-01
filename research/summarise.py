"""Print ranked tables from grid.py output. Usage: python3 research/summarise.py <out_dir>"""
import sys
from pathlib import Path

import pandas as pd

OUT = Path(sys.argv[1])
pd.set_option("display.width", 260)
pd.set_option("display.max_colwidth", 72)
pd.set_option("display.max_rows", 200)


def pct(df, cols):
    d = df.copy()
    for c in cols:
        d[c] = (d[c] * 100).round(2)
    return d


for tag in (sys.argv[2].split(",") if len(sys.argv) > 2 else ("world_exp", "world_r10", "us_exp", "us_r10")):
    fp = pd.read_csv(OUT / f"dca_full_{tag}.csv")
    r10 = pd.read_csv(OUT / f"dca_roll10_{tag}.csv")
    r20 = pd.read_csv(OUT / f"dca_roll20_{tag}.csv")
    h1 = pd.read_csv(OUT / f"dca_half1_{tag}.csv")
    h2 = pd.read_csv(OUT / f"dca_half2_{tag}.csv")
    m = fp[["rule", "family", "irr", "irr_vs_base", "sharpe", "mdd", "gilt_share"]].merge(
        r10[["rule", "median_ratio", "win_rate", "p05_ratio"]].rename(columns=lambda c: c if c == "rule" else "r10_" + c), on="rule").merge(
        r20[["rule", "median_ratio", "win_rate", "p05_ratio"]].rename(columns=lambda c: c if c == "rule" else "r20_" + c), on="rule").merge(
        h1[["rule", "irr_vs_base"]].rename(columns={"irr_vs_base": "h1_irr_vs"}), on="rule").merge(
        h2[["rule", "irr_vs_base"]].rename(columns={"irr_vs_base": "h2_irr_vs"}), on="rule")
    m = pct(m, ["irr", "irr_vs_base", "mdd", "gilt_share", "r10_median_ratio", "r10_p05_ratio", "r20_median_ratio", "r20_p05_ratio", "h1_irr_vs", "h2_irr_vs"])
    m["r10_win_rate"] = (m["r10_win_rate"] * 100).round(0)
    m["r20_win_rate"] = (m["r20_win_rate"] * 100).round(0)
    m["sharpe"] = m["sharpe"].round(3)
    print(f"\n==================== DCA {tag}  full {fp['from'][0]} -> {fp['to'][0]}  (base IRR {fp['irr'][0]*100:.2f}%, Sharpe {fp['sharpe'][0]:.3f}, MDD {fp['mdd'][0]*100:.1f}%)")
    print("--- top 15 by full-period IRR")
    print(m.sort_values("irr", ascending=False).head(15).to_string(index=False))
    print("--- top 10 by Sharpe")
    print(m.sort_values("sharpe", ascending=False).head(10).to_string(index=False))
    print("--- top 10 by smallest MDD among rules with IRR within 1pp of base")
    print(m[m.irr_vs_base > -1.0].sort_values("mdd", ascending=False).head(10).to_string(index=False))
    print("--- named rules")
    keys = ["DCA every month", "Gate +1.5 / sweep +0.0", "Gate +2.0 / sweep +0.0", "Gate +2.0 / sweep never",
            "Trend 10m SMA, new cash only", "Trend 10m SMA, whole portfolio", "12m momentum vs gilts, whole portfolio"]
    print(m[m.rule.isin(keys)].to_string(index=False))
    # family best
    print("--- best of each family by full IRR")
    print(m.sort_values("irr", ascending=False).groupby("family").head(1).to_string(index=False))
    # how many rules beat DCA in both halves
    both = m[(m.h1_irr_vs > 0) & (m.h2_irr_vs > 0)]
    print(f"--- rules beating DCA IRR in BOTH halves: {len(both)} of {len(m)-1}")
    print(both.sort_values("irr", ascending=False).head(12).to_string(index=False))
    print("half1 vs half2 rank corr (spearman) of irr_vs_base:", round(m[["h1_irr_vs", "h2_irr_vs"]].corr(method="spearman").iloc[0, 1], 3))
