"""Robustness of the SD+trend rule across Z lookback windows. Usage: python3 research/sd_trend_check.py <out_dir>"""
import pickle, sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
from grid import full_period
OUT = Path(sys.argv[1])
W, U = pickle.load(open(OUT / "markets.pkl", "rb"))
pd.set_option("display.width", 250)
rows = []
cases = [(W, "exp", "1982-02-01", "2004-01-01"), (W, "r5", "1982-02-01", "2004-01-01"), (W, "r10", "1982-02-01", "2004-01-01"),
         (W, "r15", "1992-02-01", "2009-01-01"), (W, "r20", "1992-02-01", "2009-01-01"),
         (U, "exp", "1891-03-01", "1952-01-01"), (U, "r10", "1891-03-01", "1952-01-01"), (U, "r20", "1891-03-01", "1952-01-01")]
for mk, sig, lo, mid in cases:
    rules = [en.rule_dca(), en.rule_trend_switch()] + [en.rule_sd_trend(go, gi, sig) for go in (0.5, 1.0, 1.5) for gi in (0.0, -1.0)]
    a = full_period(mk, rules, sig, "dca", lo=lo)
    b = full_period(mk, rules, sig, "dca", lo=lo, hi=mid)
    c = full_period(mk, rules, sig, "dca", lo=mid)
    for i in range(len(rules)):
        rows.append({"market": mk.label, "signal": sig, "period": f"{a['from'][i][:4]}-{a['to'][i][:4]}", "rule": rules[i].name,
                     "irr_vs_dca": round(a.irr_vs_base[i] * 100, 2), "h1": round(b.irr_vs_base[i] * 100, 2), "h2": round(c.irr_vs_base[i] * 100, 2),
                     "sharpe": round(a.sharpe[i], 3), "dca_sharpe": round(a.sharpe[0], 3), "mdd": round(a.mdd[i] * 100, 1),
                     "dca_mdd": round(a.mdd[0] * 100, 1), "gilt_share": round(a.gilt_share[i] * 100, 1)})
df = pd.DataFrame(rows)
df.to_csv(OUT / "sd_trend_check.csv", index=False)
print(df[df.rule != "DCA every month"].to_string(index=False))
