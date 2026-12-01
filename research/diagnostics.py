"""Z distribution and forward returns by Z bucket, world GBP (1972+) and US (1871+)."""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
from engine import market_from_daily, market_from_monthly

DATA = Path(sys.argv[1])
OUT = Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
daily = pd.read_csv(DATA / "world_daily.csv", index_col=0, parse_dates=True)
us = pd.read_csv(DATA / "us_monthly.csv", index_col=0, parse_dates=True)
W = market_from_daily(daily, "world_gbp_tr", "park_tr",
    {"exp": (None, 520), "r5": (260, 260), "r10": (520, 520), "r15": (780, 780), "r20": (1040, 1040)}, "World GBP")
U = market_from_monthly(us, {"exp": (None, 120), "r10": (120, 120), "r20": (240, 240)}, "US 1871")
import pickle; pickle.dump((W, U), open(OUT / "markets.pkl", "wb"))

bins = [-np.inf, -1.0, 0.0, 0.5, 1.0, 1.5, 2.0, np.inf]
labels = ["< -1", "-1..0", "0..0.5", "0.5..1", "1..1.5", "1.5..2", "> 2"]
rows = []
for mk in (W, U):
    for sig in mk.z:
        z = mk.z[sig]
        ok = ~np.isnan(z) & ~np.isnan(mk.re)
        zz = z[ok]
        print(f"\n{mk.label} signal={sig}: months={ok.sum()} from {mk.dates[ok][0].date()}  "
              f"mean z={zz.mean():+.2f} median={np.median(zz):+.2f}  "
              f"z<0 {np.mean(zz<0):.0%}  z<-1 {np.mean(zz<-1):.0%}  z>=1.5 {np.mean(zz>=1.5):.0%}  z>=2 {np.mean(zz>=2):.0%}")
        lr_e = np.log1p(mk.re); lr_g = np.log1p(mk.rg)
        n = len(z)
        for h in (12, 36, 60, 120):
            fe = np.full(n, np.nan); fg = np.full(n, np.nan); fdd = np.full(n, np.nan)
            ce = np.concatenate([[0], np.nancumsum(lr_e)])
            cg = np.concatenate([[0], np.nancumsum(lr_g)])
            for t in range(n - h):
                if np.isnan(mk.re[t:t+h]).any(): continue
                fe[t] = np.exp((ce[t+h]-ce[t]) * 12 / h) - 1
                fg[t] = np.exp((cg[t+h]-cg[t]) * 12 / h) - 1
                path = ce[t:t+h+1] - ce[t]
                fdd[t] = np.exp((path - np.maximum.accumulate(path)).min()) - 1
            b = pd.cut(pd.Series(z), bins, labels=labels)
            df = pd.DataFrame({"b": b, "fe": fe, "fg": fg, "ex": fe - fg, "dd": fdd}).dropna()
            g = df.groupby("b", observed=False)
            res = pd.DataFrame({"n": g.size(), "eq_cagr": g.fe.median(), "eq_mean": g.fe.mean(),
                                "excess_vs_gilt": g.ex.median(), "p_eq_beats_gilt": g.ex.apply(lambda x: (x > 0).mean()),
                                "median_maxdd": g.dd.median(), "worst_cagr": g.fe.min()})
            res["all_eq_cagr_median"] = df.fe.median()
            for lab, r in res.iterrows():
                rows.append({"market": mk.label, "signal": sig, "h": h, "bucket": lab, **r.to_dict()})
            if sig in ("exp", "r10"):
                print(f"  fwd {h//12}y   " + "  ".join(f"{lab}: n={int(r.n)} {r.eq_cagr*100:5.1f}% (P>gilt {r.p_eq_beats_gilt:.0%})" for lab, r in res.iterrows() if r.n > 0))
pd.DataFrame(rows).to_csv(OUT / "forward_by_bucket.csv", index=False)
