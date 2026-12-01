"""Ranked lump sum tables. Usage: python3 research/summarise_lump.py <out_dir>"""
import sys
from pathlib import Path

import pandas as pd

OUT = Path(sys.argv[1])
pd.set_option("display.width", 260)
pd.set_option("display.max_colwidth", 80)
cols = ["rule", "family", "median_cagr", "mean_cagr", "p05_cagr", "median_ratio", "mean_ratio", "win_rate", "tie_rate",
        "p05_ratio", "median_sharpe", "median_mdd", "worst_mdd", "gilt_share"]
for tag in (sys.argv[2].split(",") if len(sys.argv) > 2 else ("world_exp", "world_r10", "us_exp", "us_r10")):
    for H in (12, 36, 60, 120):
        d = pd.read_csv(OUT / f"lump_h{H}_{tag}.csv")[cols].copy()
        for c in ["median_cagr", "mean_cagr", "p05_cagr", "median_ratio", "mean_ratio", "p05_ratio", "median_mdd", "worst_mdd", "gilt_share", "win_rate", "tie_rate"]:
            d[c] = (d[c] * 100).round(1)
        d["median_sharpe"] = d["median_sharpe"].round(2)
        print(f"\n=========== LUMP {tag} H={H//12}y  n_starts={pd.read_csv(OUT / f'lump_h{H}_{tag}.csv')['n_starts'][0]}")
        print(d.iloc[[0]].to_string(index=False))
        print("--- top 8 by mean terminal ratio vs lump now")
        print(d.sort_values("mean_ratio", ascending=False).head(8).to_string(index=False))
        print("--- top 6 by worst MDD (shallowest) with mean ratio > -2%")
        print(d[d.mean_ratio > -2].sort_values("worst_mdd", ascending=False).head(6).to_string(index=False))
        keys = ["Stagger 3m", "Stagger 6m", "Stagger 12m", "Stagger 24m", "Gate +1.5 / sweep +0.0", "Gate +2.0 / sweep +0.0", "Gate +1.0 / sweep +0.0",
                "Trend 10m SMA, whole portfolio"]
        print("--- named")
        print(d[d.rule.isin(keys)].to_string(index=False))
