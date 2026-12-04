"""FTSE 250 sleeve test, Dec 2026. Usage: python3 research/f250_build250.py <data_dir> [args]. Pull data with f250_pull.py."""
import sys
import pandas as pd, numpy as np
from pathlib import Path
S=Path(sys.argv.pop(1))  # data dir with daily.parquet and kf/
d = pd.read_parquet(S/"daily.parquet")
m = d.resample("ME").last()
lr = np.log(m).diff()
y, x = lr["S250.L"], lr["^FTMC"]
def ols(a, b):
    X = np.column_stack([np.ones(len(b)), b]); coef, *_ = np.linalg.lstsq(X, a, rcond=None)
    res = a - X@coef; r2 = 1 - res.var()/a.var(); return coef, r2, res
ov = pd.concat([y, x], axis=1).dropna().loc["2009-05":]
coef, r2, res = ols(ov.iloc[:,0].values, ov.iloc[:,1].values)
print(f"Full overlap {ov.index[0].date()}..{ov.index[-1].date()} n={len(ov)}: alpha={coef[0]*1200:.2f}%/yr beta={coef[1]:.3f} R2={r2:.4f} resid sd={res.std()*np.sqrt(12)*100:.2f}%/yr")
# Out of sample: fit 2009-05..2017-12, test 2018..2026
tr = ov.loc[:"2017-12"]; te = ov.loc["2018-01":]
c2, r22, _ = ols(tr.iloc[:,0].values, tr.iloc[:,1].values)
pred = c2[0] + c2[1]*te.iloc[:,1]
yrs = len(te)/12
print(f"Train fit alpha={c2[0]*1200:.2f}%/yr beta={c2[1]:.3f}. Test 2018-26: actual S250 {np.expm1(te.iloc[:,0].sum()/yrs)*100:.2f}%/yr, synthetic {np.expm1(pred.sum()/yrs)*100:.2f}%/yr")
# Also daily-weekly check of alpha by subperiod
for a,b in [("2009-05","2013-12"),("2014-01","2019-12"),("2020-01","2026-11")]:
    s = ov.loc[a:b]; c,_,_ = ols(s.iloc[:,0].values, s.iloc[:,1].values); print(f"  alpha {a}..{b}: {c[0]*1200:.2f}%/yr beta {c[1]:.3f}")
# Build chain monthly TR index: synthetic pre-2009-04, S250 after
syn = coef[0] + coef[1]*x
chain = pd.concat([syn.loc[:"2009-04-30"], y.loc["2009-05-31":]]).dropna()
idx = np.exp(chain.cumsum())
idx.to_csv(S/"ftse250_tr_monthly.csv", header=["ftse250_tr"])
print("Chain", idx.index[0].date(), "->", idx.index[-1].date(), f"CAGR {np.expm1(chain.mean()*12)*100:.2f}%")
# Daily synthetic for weekly desk test: daily FTMC price + alpha/252, splice S250 at 2009-04
dx = np.log(d["^FTMC"].dropna()).diff()
dsyn = (coef[0]*12/252 + coef[1]*dx).loc[:"2009-04-01"]
dy = np.log(d["S250.L"].dropna()).diff().loc["2009-04-02":]
dch = pd.concat([dsyn, dy]).dropna()
pd.Series(np.exp(dch.cumsum()), name="close").to_frame().to_parquet(S/"ftse250_tr_daily.parquet")
