"""Step DeepDip check: 80% at Z>=+1.5, 100% normally, 130% (70% 1x + 30% daily-reset 2x) once Z<=-1.0, held until Z>=0.
Compared with always 100% and with a constant mix at the SAME average exposure.
World GBP daily 1972-2026 (cash = UK 3m interbank). US S&P 500 daily TR 1928-2026 (cash = 3m T-bill).
2x sleeve: daily 2*r - cash - 1.0%/yr (TER + swap spread). 5 bps round-trip on trades.
Usage: python3 research/stepdip_check.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
sys.path.insert(0, str(Path(__file__).parent))
import engine as en
D = Path(sys.argv[1])
rd = lambda f: pd.to_numeric(pd.read_csv(D / f, index_col=0, parse_dates=True).iloc[:, 0], errors="coerce").dropna()
FEE2X = 0.010

def accrue(days, annual):
    a = annual.reindex(days.union(annual.index)).ffill().reindex(days).bfill().values
    dt = np.concatenate([[0.0], np.diff(days.values).astype("timedelta64[D]").astype(float) / 365.25])
    return a, dt

def build(eq, rate_m):
    days = eq.index
    rate, dt = accrue(days, rate_m)
    cash = np.exp(np.cumsum(np.log1p(rate * dt)))
    r = eq.pct_change().fillna(0.0).values
    r2 = 2 * r - rate * dt - FEE2X * dt
    lev = np.cumprod(1 + r2)
    return pd.DataFrame({"x1": eq.values / eq.values[0], "x2": lev, "cash": cash}, index=days)

w = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True)["world_gbp_tr"]
world = build(w, rd("fred_IR3TIB01GBM156N.csv") / 100)
spx = rd("_GSPC.csv")
sh = pd.read_csv(D / "us_monthly.csv", index_col=0, parse_dates=True)["dy"].dropna()
dy, dt = accrue(spx.index, sh)
dy[spx.index > sh.index[-1]] = 0.0135
us_tr = pd.Series(np.exp(np.log(spx.values) + np.cumsum(np.log1p(dy * dt))), index=spx.index)
tb = rd("fred_TB3MS.csv") / 100
tb = pd.concat([pd.Series([tb.iloc[0]], index=[pd.Timestamp("1927-12-01")]), tb])
us = build(us_tr, tb)

def monthly(df, window):
    first = df.groupby([df.index.year, df.index.month]).head(1).index
    M = df.reindex(first)
    R = (M.shift(-1) / M - 1).iloc[:-1]
    wk = df["x1"].resample("W-FRI").last().dropna()
    z = pd.Series(en.causal_z(wk.values, window, window), index=wk.index)
    idx = np.searchsorted(wk.index.values, R.index.values, side="left") - 1
    R["z"] = np.where(idx >= 0, z.values[np.clip(idx, 0, None)], np.nan)
    return R.dropna()

def step_weights(z):
    """Return (w1, w2, wc) per month. Boost held from Z<=-1 until Z>=0. Trim at Z>=+1.5."""
    n = len(z); W = np.zeros((n, 3)); boost = False
    for i, zi in enumerate(z):
        if boost and zi >= 0.0: boost = False
        if (not boost) and zi <= -1.0: boost = True
        if boost: W[i] = (0.70, 0.30, 0.0)
        elif zi >= 1.5: W[i] = (0.80, 0.0, 0.20)
        else: W[i] = (1.0, 0.0, 0.0)
    return W

def const_weights(n, e):
    if e >= 1: return np.tile([2 - e, e - 1, 0.0], (n, 1))
    return np.tile([e, 0.0, 1 - e], (n, 1))

def port(R, W):
    rp = W[:, 0] * R.x1.values + W[:, 1] * R.x2.values + W[:, 2] * R.cash.values
    turn = np.abs(np.diff(W, axis=0, prepend=W[:1])).sum(axis=1) / 2
    return rp - 0.0005 * turn

def stats(rp, rc):
    lr = np.log1p(rp); n = len(rp)
    cagr = np.exp(lr.sum() * 12 / n) - 1
    ex = rp - rc; sh = ex.mean() / ex.std() * np.sqrt(12)
    cum = np.cumsum(lr); mdd = np.exp((cum - np.maximum.accumulate(np.maximum(cum, 0))).min()) - 1
    return cagr, sh, mdd

def dca_irr(rp):
    V = 0.0
    for x in rp: V = (V + 1) * (1 + x)
    return en.irr_dca(np.array([V]), len(rp))[0]

rows = []
for name, df, start in (("World GBP", world, None), ("US S&P 500", us, None)):
    for win, wl in ((520, "10y"), (260, "5y")):
        R = monthly(df, win)
        Wst = step_weights(R.z.values)
        expo = Wst[:, 0] + 2 * Wst[:, 1]
        periods = [(R.index[0], R.index[-1])]
        if name == "World GBP":
            periods += [(pd.Timestamp("1982-01-01"), pd.Timestamp("2003-12-31")), (pd.Timestamp("2004-01-01"), R.index[-1]),
                        (pd.Timestamp("2006-01-01"), pd.Timestamp("2016-12-31")), (pd.Timestamp("2017-01-01"), R.index[-1])]
        else:
            periods += [(R.index[0], pd.Timestamp("1980-12-31")), (pd.Timestamp("1981-01-01"), R.index[-1]),
                        (pd.Timestamp("1995-01-01"), pd.Timestamp("2012-12-31"))]
        for lo, hi in periods:
            m = (R.index >= lo) & (R.index <= hi)
            if m.sum() < 60: continue
            Rm = R[m]; Wm = Wst[m]; e = expo[m].mean()
            rc = Rm.cash.values
            s_rp = port(Rm, Wm); b_rp = port(Rm, const_weights(m.sum(), 1.0)); c_rp = port(Rm, const_weights(m.sum(), e))
            c125 = port(Rm, const_weights(m.sum(), 1.25))
            S, B, C, K = stats(s_rp, rc), stats(b_rp, rc), stats(c_rp, rc), stats(c125, rc)
            # rolling 10y cohorts: step vs matched constant (per-cohort exposure)
            wins_b = wins_c = n_c = 0
            for s0 in range(0, m.sum() - 120 + 1):
                sl = slice(s0, s0 + 120)
                ee = expo[m][sl].mean()
                cc = port(Rm.iloc[sl], const_weights(120, ee))
                g = np.log1p(s_rp[sl]).sum()
                wins_b += g > np.log1p(b_rp[sl]).sum(); wins_c += g > np.log1p(cc).sum(); n_c += 1
            rows.append({"data": name, "Z": wl, "period": f"{Rm.index[0]:%Y}-{Rm.index[-1]:%Y}", "avg expo %": round(e * 100, 1),
                         "boost months %": round((Wm[:, 1] > 0).mean() * 100, 1),
                         "CAGR step": round(S[0] * 100, 2), "100%": round(B[0] * 100, 2), "matched": round(C[0] * 100, 2), "const125": round(K[0] * 100, 2),
                         "step-100": round((S[0] - B[0]) * 100, 2), "step-matched": round((S[0] - C[0]) * 100, 2),
                         "Sh step": round(S[1], 2), "Sh 100": round(B[1], 2), "Sh matched": round(C[1], 2),
                         "DD step": round(S[2] * 100), "DD 100": round(B[2] * 100), "DD matched": round(C[2] * 100),
                         "DCA step-100": round((dca_irr(s_rp) - dca_irr(b_rp)) * 100, 2),
                         "10y cohorts": n_c, "win vs 100 %": round(wins_b / max(n_c, 1) * 100) if n_c else None,
                         "win vs matched %": round(wins_c / max(n_c, 1) * 100) if n_c else None})
df = pd.DataFrame(rows)
df.to_csv(D / "stepdip_check.csv", index=False)
pd.set_option("display.width", 300); pd.set_option("display.max_columns", 40)
print(df.to_string(index=False))
