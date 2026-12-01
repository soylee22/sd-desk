"""Each parking episode of a gate rule on SWDA: price parked at, price swept at, gilt return, gain from waiting.
Usage: python3 research/swda_episodes.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
D = Path(sys.argv[1])
s = pd.read_csv(D / "SWDA.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna().loc["2009-11-06":]
r = s.pct_change(); s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
ig = pd.read_csv(D / "IGLS.L.csv", index_col=0, parse_dates=True).iloc[:, 0].dropna()
daily = pd.concat([s.rename("swda"), ig.rename("igls")], axis=1).ffill().dropna()
mk = en.market_from_daily(daily, "swda", "igls", {"real": (None, 104)}, "SWDA")
P = daily["swda"].reindex(mk.dates).values; Q = daily["igls"].reindex(mk.dates).values
z = mk.z["real"]; T = len(z)
for g, sw in ((1.5, 0.0), (1.0, 0.0), (0.0, 0.0)):
    print(f"\nGate +{g:.1f} / sweep {sw:+.1f}, real-time Z, SWDA {mk.dates[0].date()} to {mk.dates[-1].date()}")
    eps, cur = [], None
    for t in range(T):
        if np.isnan(z[t]):
            continue
        parked = z[t] >= g if g > 0 else z[t] >= 0
        if parked:
            if cur is None:
                cur = {"months": []}
            cur["months"].append(t)
        swept = (z[t] <= sw) if g > 0 else (z[t] < 0)
        if cur is not None and swept and not parked:
            cur["sweep"] = t; eps.append(cur); cur = None
    if cur is not None:
        cur["sweep"] = None; eps.append(cur)
    tot_gain = []
    for e in eps:
        ms = e["months"]; t2 = e["sweep"]
        if t2 is None:
            t2 = T - 1; note = " (still parked, valued today)"
        else:
            note = ""
        # gain per parked pound: units bought by waiting vs units bought on the day
        gains = [(Q[t2] / Q[t]) * (P[t] / P[t2]) - 1 for t in ms]
        tot_gain += gains
        print(f"  parked {mk.dates[ms[0]]:%b %Y} to {mk.dates[ms[-1]]:%b %Y} ({len(ms):2d} payments, avg price {np.mean(P[ms]):7.0f}), "
              f"swept {mk.dates[t2]:%b %Y} at {P[t2]:7.0f}, gilts {np.mean([Q[t2]/Q[t]-1 for t in ms])*100:+5.1f}%, "
              f"gain from waiting {np.mean(gains)*100:+5.1f}% per parked payment{note}")
    print(f"  all parked payments: {len(tot_gain)}, mean gain {np.mean(tot_gain)*100:+.1f}%, won {np.mean(np.array(tot_gain)>0)*100:.0f}%")
