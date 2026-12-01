"""Buy-low theory made exact: log price = a + g*t + sigma*X_t, X_t mean-reverting (AR1 / OU).
1. Estimate g, sigma, reversion speed on SWDA, world GBP 1972+, US 1871+ (full-sample line = the theory's best case).
2. Simulate monthly DCA under that model with the TRUE line known, compare gate/gobble rules with plain DCA.
Usage: python3 research/ou_theory.py <data_dir>"""
import sys
from pathlib import Path
import numpy as np, pandas as pd
D = Path(sys.argv[1])
rd = lambda f: pd.to_numeric(pd.read_csv(D / f, index_col=0, parse_dates=True).iloc[:, 0], errors="coerce").dropna()

def fit(series, per_year):
    y = np.log(series.values); x = np.arange(len(y))
    b, a = np.polyfit(x, y, 1); e = y - (a + b * x)
    phi = np.corrcoef(e[:-1], e[1:])[0, 1]
    rho_m = phi ** (per_year / 12)
    return {"g": np.expm1(b * per_year), "sigma": e.std(ddof=1), "phi": phi, "rho_m": rho_m,
            "half_life_m": np.log(0.5) / np.log(rho_m), "n_years": len(y) / per_year}

s = rd("SWDA.L.csv").loc["2009-11-06":]; r = s.pct_change(); s = s[~((r.abs() > 0.15) | (r.shift(-1).abs() > 0.15))]
w = pd.read_csv(D / "world_daily.csv", index_col=0, parse_dates=True)["world_gbp_tr"]
us = pd.read_csv(D / "us_monthly.csv", index_col=0, parse_dates=True)["eq_idx"].dropna()
P = {"SWDA 2009-2026": fit(s.resample("W-FRI").last().dropna(), 52.1775),
     "World GBP 1972-2026": fit(w.resample("W-FRI").last().dropna(), 52.1775),
     "US 1871-2023": fit(us, 12)}
for k, v in P.items():
    print(f"{k:20s} line {v['g']*100:5.1f}%/yr  1 SD {v['sigma']*100:5.1f}%  monthly AR {v['rho_m']:.3f}  half-life {v['half_life_m']:5.1f} months  ({v['n_years']:.0f} years)")

def sim(p, cash=0.035, years=15, n=4000, seed=1):
    rng = np.random.default_rng(seed)
    T = years * 12; g = np.log1p(p["g"]) / 12; rho = p["rho_m"]; sig = p["sigma"]
    X = np.empty((n, T + 1)); X[:, 0] = rng.standard_normal(n)
    for t in range(T):
        X[:, t + 1] = rho * X[:, t] + np.sqrt(1 - rho ** 2) * rng.standard_normal(n)
    logP = g * np.arange(T + 1)[None, :] + sig * X
    re = np.exp(np.diff(logP, axis=1)) - 1
    rc = (1 + cash) ** (1 / 12) - 1
    return X, re, rc

def dca(X, re, rc, gate=None, sweep=None):
    n, T = re.shape
    E = np.zeros(n); G = np.zeros(n)
    for t in range(T):
        z = X[:, t]
        if gate is None:
            E += 1
        else:
            park = z >= gate
            E += np.where(park, 0, 1); G += np.where(park, 1, 0)
            sw = z <= sweep
            E += np.where(sw, G, 0); G = np.where(sw, 0, G)
        E *= 1 + re[:, t]; G *= 1 + rc
    return E + G

print("\nSimulated 15-year monthly DCA, true line known, 4,000 paths, cash 3.5%/yr. Gain vs plain DCA, % of end value:")
rules = [(1.0, 0.0), (1.0, -0.5), (0.5, -0.5), (1.5, 0.0), (2.0, 0.0), (0.0, -0.01), (1.0, -1.0)]
for k, p in P.items():
    X, re, rc = sim(p)
    base = dca(X, re, rc)
    out = []
    for g_, s_ in rules:
        v = dca(X, re, rc, g_, s_) / base - 1
        out.append(f"park>={g_:+.1f}/buy<={s_:+.1f}: mean {v.mean()*100:+.2f}% median {np.median(v)*100:+.2f}% won {np.mean(v>0)*100:.0f}%")
    print(f"\n{k}:"); print("\n".join("  " + o for o in out))

# break-even: waiting wins if the price gets from z to s within tau* = sigma*(z-s)/(g - cash)
print("\nBreak-even wait tau* = sigma*(park - buy level)/(line growth - cash), and the model's median time to get there:")
for k, p in P.items():
    gl = np.log1p(p["g"]); c = np.log1p(0.035)
    X, re, rc = sim(p, years=40, n=3000, seed=2)
    for z0, s_ in ((1.0, -0.5), (1.5, 0.0), (2.0, 0.0)):
        tau = p["sigma"] * (z0 - s_) / (gl - c) * 12
        # time to first hit s from z0 under the model
        Xs = np.empty((3000, 480)); Xs[:, 0] = z0
        rng = np.random.default_rng(3)
        for t in range(479):
            Xs[:, t + 1] = p["rho_m"] * Xs[:, t] + np.sqrt(1 - p["rho_m"] ** 2) * rng.standard_normal(3000)
        hit = np.argmax(Xs <= s_, axis=1).astype(float); hit[~(Xs <= s_).any(axis=1)] = np.inf
        print(f"  {k:20s} from {z0:+.1f} to {s_:+.1f}: discount {p['sigma']*(z0-s_)*100:4.1f}%, break-even wait {tau:4.1f} months, "
              f"model median wait {np.median(hit):5.1f} months, share arriving in time {np.mean(hit <= tau)*100:3.0f}%")
