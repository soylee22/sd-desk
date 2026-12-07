"""ATT against world tech (TNOW then XXTW), US tech (XLKQ), Nasdaq 100 and semis ETFs, then as a rotation sleeve.

Usage: python3 research/att_vs_tech.py <daily.parquet with DFSVX, DISVX, GBP=X> <Ken French 12_Industry_Portfolios.csv>
"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
R = Path("/Users/leeslater/projects/sd-desk/research")
sys.path[:0] = [str(R), str(R.parent)]
import real_rotation as rr
import health_trusts as ht
from fetch_data import _to_weekly_iso

DAILY = Path(sys.argv[1])
rr.CHAIN.update({"NDX": ["NASL"], "USTECH": ["XLKQ"], "WTECH": ["TNOW", "XXTW"], "SEMI": ["SEMG"]})
W = rr.series(DAILY)
g0 = W["IGLS"].first_valid_index(); W.loc[:g0, "IGLS"] = W.loc[g0, "IGLS"]
att_d = ht.trust_tr("ATT")
wk = lambda s: _to_weekly_iso(pd.DataFrame({"close": s, "volume": 0.0}))["close"].reindex(W.index, method="ffill")
for tk in ["TMPL", "ATT"]:
    W[tk] = wk(ht.trust_tr(tk))
print("ATT daily from", att_d.index[0].date(), " WTECH from", W["WTECH"].first_valid_index().date())

C = ["ATT", "WTECH", "USTECH", "NDX", "SEMI", "US"]
M = W[C]["2011-01":"2026-11"].resample("ME").last().pct_change().dropna()
rows = []
for k in C:
    m = M[k]; nav = (1 + m).cumprod()
    b = np.polyfit(M["WTECH"], m, 1)
    resid = m - (b[1] + b[0] * M["WTECH"])
    rows.append({"fund": k, "ret %/yr": round(((nav.iloc[-1]) ** (12 / len(m)) - 1) * 100, 1),
                 "vol": round(m.std() * 12 ** .5 * 100, 1), "maxDD": round((nav / nav.cummax() - 1).min() * 100, 1),
                 "corr ATT": round(m.corr(M["ATT"]), 2), "R2 vs WTECH": round(m.corr(M["WTECH"]) ** 2, 2),
                 "beta vs WTECH": round(b[0], 2), "TE vs WTECH": round(resid.std() * 12 ** .5 * 100, 1),
                 "alpha %/yr": round(b[1] * 12 * 100, 1)})
print("\nmonthly GBP TR, common months"); print(pd.DataFrame(rows).to_string(index=False))

Y = W[C].resample("YE").last().pct_change().mul(100).round(1)["2011":]
Y["ATT-WTECH"] = (Y.ATT - Y.WTECH).round(1)
print("\ncalendar year %"); print(Y.to_string())

ex = (M.ATT - M.WTECH)
r36 = ((1 + M.ATT).rolling(36).apply(np.prod) ** (1/3) - (1 + M.WTECH).rolling(36).apply(np.prod) ** (1/3)).mul(100).dropna()
print("common months", M.index[0].date(), "to", M.index[-1].date()); print(f"\nrolling 3y ATT minus WTECH, pp/yr: min {r36.min():.1f} ({r36.idxmin():%Y-%m}), max {r36.max():.1f} ({r36.idxmax():%Y-%m}), "
      f"share of windows ATT ahead {(r36 > 0).mean()*100:.0f}%, latest {r36.iloc[-1]:.1f}")
up, dn = M.WTECH > 0, M.WTECH < 0
print(f"up capture {M.ATT[up].mean()/M.WTECH[up].mean()*100:.0f}%, down capture {M.ATT[dn].mean()/M.WTECH[dn].mean()*100:.0f}%")

# long history: ATT vs US business equipment (Ken French, USD -> GBP)
kf = Path(sys.argv[2]).read_text().splitlines()
i0 = next(i for i, l in enumerate(kf) if l.strip().startswith(",NoDur"))
rec = []
for l in kf[i0 + 1:]:
    p = l.split(",")
    if not p[0].strip().isdigit() or len(p[0].strip()) != 6: break
    rec.append((pd.Timestamp(p[0].strip() + "01") + pd.offsets.MonthEnd(0), float(p[6]) / 100))
be = pd.Series(dict(rec))
fx = pd.read_parquet(DAILY)["GBP=X"].ffill().resample("ME").last()
fxr = (1 / fx).pct_change()  # GBP=X is USD per GBP? check sign below
am = att_d.resample("ME").last().pct_change()
L = pd.DataFrame({"ATT": am, "BusEq_usd": be}).dropna()
print("\nGBP=X sample", fx.dropna().iloc[[0, -1]].round(3).to_dict())
for a, b in [("2000-02", "2002-09"), ("2007-10", "2009-02"), ("2021-11", "2022-12")]:
    s = L.loc[a:b]
    print(f"{a} to {b}: ATT {((1+s.ATT).prod()-1)*100:.0f}%, US BusEq (USD) {((1+s.BusEq_usd).prod()-1)*100:.0f}%")

print("\nrotation: CSP1 CUKX SJPA TMPL XWHS + tech sleeve, IRR / worst fall / tech end %")
out = []
base = ["US", "UK", "JP", "TMPL", "XWHS"]
for st in ["2013-01-01", "2016-01-01", "2019-01-01", "2021-01-01"]:
    for k in ["ATT", "WTECH", "USTECH", "NDX", "SEMI", None]:
        sl = base + ([k] if k else [])
        irr, dd, vol, mix, pk = rr.sim(W, sl, st)
        out.append({"start": st[:4], "tech": k or "none", "IRR": round(irr, 2), "maxDD": round(dd, 1), "tech end %": mix.get(k)})
print(pd.DataFrame(out).pivot(index="tech", columns="start", values=["IRR", "maxDD", "tech end %"]).to_string())
