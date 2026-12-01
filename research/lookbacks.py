"""Same key rules, different Z lookback windows, on one common period (1992+ world, 1891+ US).

Also a park-asset sensitivity: add 1%/yr to the pre-2009 cash leg (0-5y gilts beat cash in falling-rate years).
Usage: python3 research/lookbacks.py <out_dir>
"""
import copy
import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en
from grid import full_period, rolling

OUT = Path(sys.argv[1])
W, U = pickle.load(open(OUT / "markets.pkl", "rb"))
pd.set_option("display.width", 250)


def key_rules(sig):
    return [en.rule_dca(), en.rule_gate(1.5, 0.0, signal=sig), en.rule_gate(2.0, 0.0, signal=sig),
            en.rule_gate(1.0, 0.0, signal=sig), en.rule_gate(1.5, 1.5 - 1e-9, signal=sig),
            en.rule_formula(0.5, 3.0, 0.0, signal=sig), en.rule_formula(1.0, 3.0, 0.5, signal=sig),
            en.rule_tactical(2.0, 0.0, 0.0, signal=sig), en.rule_tactical(2.5, 1.0, 0.5, signal=sig),
            en.rule_sd_trend(1.5, 0.0, signal=sig)]


rows = []
for mk, sigs, lo in ((W, ("exp", "r5", "r10", "r15", "r20"), "1992-02-01"), (U, ("exp", "r10", "r20"), "1891-03-01")):
    for sig in sigs:
        fp = full_period(mk, key_rules(sig), sig, "dca", lo=lo)
        r10 = rolling(mk, key_rules(sig), sig, "dca", 120, lo=lo)
        z = mk.z[sig][mk.dates >= pd.Timestamp(lo)]
        z = z[~np.isnan(z)]
        for (_, a), (_, b) in zip(fp.iterrows(), r10.iterrows()):
            rows.append({"market": mk.label, "signal": sig, "rule": a["rule"], "irr": a["irr"] * 100,
                         "irr_vs_dca": a["irr_vs_base"] * 100, "sharpe": a["sharpe"], "mdd": a["mdd"] * 100,
                         "gilt_share": a["gilt_share"] * 100, "r10_median_vs_dca": b["median_ratio"] * 100,
                         "r10_win": b["win_rate"] * 100, "pct_z_below_0": (z < 0).mean() * 100,
                         "pct_z_above_1_5": (z >= 1.5).mean() * 100})
df = pd.DataFrame(rows).round(2)
df.to_csv(OUT / "lookbacks.csv", index=False)
print(df.to_string(index=False))

# park sensitivity: world, exp signal, +1%/yr on park before 2009-04
W2 = copy.deepcopy(W)
pre = W2.dates < pd.Timestamp("2009-04-17")
W2.rg = np.where(pre, (1 + W2.rg) * (1.01 ** (1 / 12)) - 1, W2.rg)
fp = full_period(W2, key_rules("exp"), "exp", "dca")
print("\nPark +1%/yr before 2009 (world, expanding Z):")
print(fp[["rule", "irr", "irr_vs_base", "sharpe", "mdd", "gilt_share"]].round(4).to_string(index=False))
