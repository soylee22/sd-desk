"""FTSE 250 sleeve test, Dec 2026. Usage: python3 research/f250_desk250.py <data_dir> [args]. Pull data with f250_pull.py."""
import sys
import sys, numpy as np, pandas as pd
from pathlib import Path
sys.path.insert(0, "/Users/leeslater/projects/sd-desk"); sys.path.insert(0, "/Users/leeslater/projects/sd-desk/research")
from fetch_data import welford_ols, _to_weekly_iso
from rotation_check import irr_monthly
S=Path(sys.argv.pop(1))  # data dir with daily.parquet and kf/
d = pd.read_parquet(S/"daily.parquet")
f250 = pd.read_parquet(S/"ftse250_tr_daily.parquet")["close"]
fx = d["GBP=X"].ffill()
def gbp(sym): s = d[sym].dropna(); return s * fx.reindex(s.index).ffill().bfill()
# AVSG splice: 70/30 DFSVX/DISVX GBP daily rebal, then AVSG.L native
b = pd.concat([np.log(gbp("DFSVX")).diff(), np.log(gbp("DISVX")).diff()], axis=1).dropna()
blend = 100*np.cumprod(1 + (np.expm1(b)*[0.7,0.3]).sum(axis=1))
av = d["AVSG.L"].dropna()
pre = blend.loc[:av.index[0]]; avs = pd.concat([pre.iloc[:-1]*av.iloc[0]/pre.iloc[-1], av])
ser = {"CSP1": d["CSP1.L"].dropna(), "CUKX": d["CUKX.L"].dropna(), "SJPA": d["SJPA.L"].dropna(), "AVSG": avs, "F250": f250,
       "SWDA": d["SWDA.L"].dropna(), "IGLS": d["IGLS.L"].dropna()}
W = pd.DataFrame({k: _to_weekly_iso(pd.DataFrame({"close": v, "volume": 0.0}))["close"] for k, v in ser.items()}).loc["2010-09-13":].ffill().dropna()
print("weekly", W.index[0].date(), W.index[-1].date(), len(W))
# today's Z, desk method (max history from 2010-09-13)
print("Z now:", {k: round(welford_ols(W[k].values)["z"], 2) for k in ["CSP1","CUKX","SJPA","AVSG","F250"]})
print("trend %/yr:", {k: round(welford_ols(W[k].values)["trend_pct"], 1) for k in ["CSP1","CUKX","SJPA","AVSG","F250"]})
first = W.groupby([W.index.year, W.index.month]).head(1).index
def sim(sleeves, start, rule="cheapest", gate=1.5):
    hold = {k: 0.0 for k in sleeves}; park = 0.0; flows = []; vals = []; picks = []
    months = [t for t in first if t >= pd.Timestamp(start)]
    for i, t in enumerate(months):
        j = W.index.get_loc(t)
        z = {k: welford_ols(W[k].values[:j+1])["z"] for k in sleeves}
        best = min(z, key=z.get)
        if rule == "equal":
            for k in sleeves: hold[k] += 1/len(sleeves)
        elif z[best] >= gate: park += 1; picks.append("CASH")
        else:
            hold[best] += 1; picks.append(best)
            if z[best] <= 0 and park: hold[best] += park; park = 0
        flows.append(1.0)
        nxt = months[i+1] if i+1 < len(months) else W.index[-1]
        seg = W.loc[t:nxt]
        g = seg.iloc[-1]/seg.iloc[0]
        for k in sleeves: hold[k] *= g[k]
        park *= g["IGLS"]
    term = sum(hold.values()) + park
    return irr_monthly(np.array(flows), term), {k: round(v/term,2) for k,v in hold.items()}, pd.Series(picks).value_counts(normalize=True).round(2).to_dict()
for start in ["2015-10-01", "2018-01-01"]:
    print(f"\nDCA from {start} to {W.index[-1].date()} (desk weekly channel, fit from 2010-09):")
    for lab, sl in [("4 now", ["CSP1","CUKX","SJPA","AVSG"]), ("5: +F250", ["CSP1","CUKX","SJPA","AVSG","F250"]), ("swap F250 for CUKX", ["CSP1","F250","SJPA","AVSG"])]:
        irr, mix, pk = sim(sl, start)
        eirr, _, _ = sim(sl, start, rule="equal")
        print(f"  {lab:20s} IRR {irr*100:5.2f}%  equal-split {eirr*100:5.2f}%  picks {pk}")
    wirr, _, _ = sim(["SWDA"], start, rule="equal")
    print(f"  {'world SWDA':20s} IRR {wirr*100:5.2f}%")
