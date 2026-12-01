"""DCA and lump rules on SWDA itself (2011-11 to 2026-11), real-time Z vs hindsight Z, IGLS as the park leg.
Usage: python3 research/swda_dca.py <data_dir>"""
import sys, copy
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
from grid import full_period, rolling
D = Path(sys.argv[1])
s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna().loc["2009-11-06":]
r = s.pct_change(); s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
ig = pd.read_csv(D / "IGLS.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna()
daily = pd.concat([s.rename("swda"), ig.rename("igls")], axis=1).ffill().dropna()
mk = en.market_from_daily(daily, "swda", "igls", {"real": (None, 104)}, "SWDA")
# hindsight Z: full-sample fit on all weekly closes to Nov 2026, read at each decision date
wk = daily["swda"].resample("W-FRI").last().dropna()
y = np.log(wk.values); x = np.arange(len(y)); b, a = np.polyfit(x, y, 1); res = y - (a + b * x)
zh = res / res.std(ddof=1)
idx = np.searchsorted(wk.index.values, mk.dates.values, side="left") - 1
mk.z["hind"] = np.where(idx >= 0, zh[np.clip(idx, 0, None)], np.nan)
mk.z["hind"][np.isnan(mk.z["real"])] = np.nan
mk.z["exp"] = mk.z["real"]  # DCA and lump-now ignore Z
pd.set_option("display.width", 220); pd.set_option("display.max_colwidth", 60)

def rules(sig):
    return [en.rule_dca(),
            en.rule_gate(0.0, 0.0 - 1e-9, signal=sig),   # buy only below the line, else park; sweep as soon as below
            en.rule_gate(0.5, 0.0, signal=sig),          # buy near/below the line, sweep the pot at the line
            en.rule_gate(1.0, 0.0, signal=sig), en.rule_gate(1.0, -1.0, signal=sig),
            en.rule_gate(1.5, 0.0, signal=sig), en.rule_gate(1.5, -0.5, signal=sig), en.rule_gate(2.0, 0.0, signal=sig),
            en.rule_ramp(0.0, 1.5, 0.0, signal=sig), en.rule_formula(0.5, 3.0, 0.0, signal=sig), en.rule_formula(1.0, 3.0, 0.5, signal=sig),
            en.rule_tactical(1.5, 0.0, 0.0, signal=sig)]

for sig, name in (("real", "REAL-TIME line"), ("hind", "HINDSIGHT line (look-ahead, not tradable)")):
    fp = full_period(mk, rules(sig), sig, "dca")
    r5 = rolling(mk, rules(sig), sig, "dca", 60)
    out = pd.DataFrame({"rule": fp.rule, "IRR %": (fp.irr * 100).round(2), "vs DCA pp": (fp.irr_vs_base * 100).round(2),
                        "end value vs DCA %": (fp.V_vs_base * 100).round(2), "avg gilts %": (fp.gilt_share * 100).round(1),
                        "Sharpe": fp.sharpe.round(2), "max DD %": (fp.mdd * 100).round(1),
                        "5y windows won %": (r5.win_rate * 100).round(0), "5y median vs DCA %": (r5.median_ratio * 100).round(2)})
    print(f"\nDCA {name}: {fp['from'][0]} to {fp['to'][0]}, {fp['months'][0]} monthly payments, {r5.n_starts[0]} rolling 5y windows")
    print(out.to_string(index=False))

lr = lambda sig: [en.rule_lump_now(), en.rule_gate(0.0, 0.0 - 1e-9, signal=sig), en.rule_gate(1.0, 0.0, signal=sig),
                  en.rule_gate(1.5, 0.0, signal=sig), en.rule_gate(1.5, 0.0, maxwait=12, signal=sig), en.rule_formula(0.0, 1.0, 0.0, signal=sig, n_months=6)]
for sig, name in (("real", "REAL-TIME"), ("hind", "HINDSIGHT")):
    print(f"\nLUMP {name}")
    for H in (12, 24, 36, 60):
        lp = rolling(mk, lr(sig), sig, "lump", H)
        print(f"  {H//12}y hold ({lp.n_starts[0]} starts): " + " | ".join(f"{a.rule}: mean {a.mean_ratio*100:+.1f}% win {a.win_rate*100:.0f}% tie {a.tie_rate*100:.0f}%" for a in lp.iloc[1:].itertuples()))
