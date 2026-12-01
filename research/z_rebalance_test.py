"""Rebalance timing from the SD channel against a plain annual rebalance, lump sum, fixed stock target.

Question: if the portfolio rebalances when the SD channel Z reaches a level (the signal view), instead of
every December, does it earn more?

Data
  World, GBP, 1972 to 2026 (proxies and fees as setup_ab_test.py):
    A1 SWDA + VGGS (unhedged world stocks, GBP-hedged global government bonds)
    B2 WDGA + IBTM (GBP-hedged world stocks, unhedged US 7-10y Treasuries)
  US, USD, 1871 to 2024 (Shiller total return stocks, US 10y bond), as an out-of-sample check.
Z: causal SD channel of the stock level (engine.causal_z, log OLS line). Line windows: rolling 5 years,
rolling 10 years (the dashboard default) and expanding. Z at a month end uses only data to that month end.

Rules (target fixed at w, cost 0.05% a side on the traded amount)
  never, annual (December), band 5pp, band 10pp
  cross T      rebalance when Z crosses above +T or below -T
  agree T      each month: sell stocks to target if overweight and Z >= +T, buy stocks to target if
               underweight and Z <= -T, else hold
  zones        dashboard rule: rebalance on entry to caution (Z >= +1.5, exit at Z <= +0.5) and when
               Z crosses below 0 (the sweep line)
  annual gated December only, skip the sale of stocks if Z < 0, skip the purchase of stocks if Z > +1

Usage: python3 research/z_rebalance_test.py <data dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en  # noqa: E402
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import boot_p, sharpe  # noqa: E402
from igwd_bond_test import yahoo  # noqa: E402

COST = 0.0005
RULES = (["never", "annual", "band 5", "band 10"]
         + [f"cross {t}" for t in (1.0, 1.5, 2.0)]
         + [f"agree {t}" for t in (0.0, 0.5, 1.0, 1.5)]
         + ["zones", "annual gated"])
Z_RULES = [r for r in RULES if r.split()[0] in ("cross", "agree", "zones") or r == "annual gated"]


def sim(rs, rb, months, z, w, rule):
    """Monthly returns, number of rebalances, traded fraction. Decision at month end i uses z[i]."""
    S, B = w, 1.0 - w
    out = np.empty(len(rs))
    n_reb, traded = 0, 0.0
    caution = False
    kind = rule.split()[0]
    T = float(rule.split()[1]) if kind in ("cross", "agree", "band") else None
    for i in range(len(rs)):
        t0 = S + B
        S *= 1 + rs[i]
        B *= 1 + rb[i]
        tot = S + B
        sh = S / tot
        zi, zp = z[i], (z[i - 1] if i else np.nan)
        do = False
        if rule == "annual":
            do = months[i] == 12
        elif kind == "band":
            do = abs(sh - w) > T / 100
        elif kind == "cross":
            do = not np.isnan(zp) and ((zi >= T > zp) or (zi <= -T < zp))
        elif kind == "agree":
            do = (sh > w and zi >= T) or (sh < w and zi <= -T)
        elif rule == "zones":
            if not caution and zi >= 1.5:
                caution, do = True, True
            elif caution and zi <= 0.5:
                caution = False
            if not np.isnan(zp) and zi <= 0 < zp:
                do = True
        elif rule == "annual gated":
            do = months[i] == 12 and not ((sh > w and zi < 0) or (sh < w and zi > 1))
        if do and abs(sh - w) > 1e-4:
            tr = abs(S - w * tot)
            tot -= COST * 2 * tr
            S, B = w * tot, (1 - w) * tot
            n_reb += 1
            traded += tr / tot
        out[i] = (S + B) / t0 - 1
    return out, n_reb, traded


def stats(r: pd.Series, cash: pd.Series | None):
    w = (1 + r).cumprod()
    yrs = len(r) / 12
    d = {"CAGR": (w.iloc[-1] ** (1 / yrs) - 1) * 100, "vol": r.std() * np.sqrt(12) * 100,
         "maxDD": (w / w.cummax() - 1).min() * 100}
    if cash is not None:
        d["Sharpe"] = sharpe(r, cash)
    return d


def boot_mean_p(a: pd.Series, b: pd.Series, n: int = 4000, block: int = 12, seed: int = 0) -> float:
    """Two-sided p-value for mean monthly log return difference a - b, circular block bootstrap."""
    d = (np.log1p(a) - np.log1p(b)).values
    T = len(d)
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, T, size=(n, int(np.ceil(T / block))))
    idx = ((starts[:, :, None] + np.arange(block)) % T).reshape(n, -1)[:, :T]
    m = d[idx].mean(1)
    obs = d.mean()
    return float((np.abs(m - m.mean()) >= abs(obs)).mean())


def world(data: Path):
    df, cash = sv.build(data)
    idx = df.index
    fx = sv.sf.fred(data, "DEXUSUK").reindex(idx).ffill()
    us3m = sv.sf.fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100
    fvx, tnx = (yahoo(data, n).reindex(idx).ffill() for n in ("FVX", "TNX"))
    gap = (cash.shift(1) - us3m.shift(1)) / 12
    b85 = sv.sf.par_bond_return(fvx + (tnx - fvx) * 3.5 / 5, 8.5).reindex(idx)
    X = pd.DataFrame({
        "SWDA": df["eq"] - 0.0020 / 12,
        "WDGA": (1 + df["eq"]) * (fx / fx.shift(1)) - 1 + gap - 0.0009 / 12,
        "VGGS": df["global10h"],
        "IBTM": (1 + b85 - 0.0007 / 12) * (fx.shift(1) / fx) - 1,
    }).dropna()
    lvl = (1 + df["eq"].fillna(0)).cumprod()
    Z = {name: pd.Series(en.causal_z(lvl.values, win, wu), index=lvl.index).reindex(X.index)
         for name, (win, wu) in {"r5": (60, 60), "r10": (120, 120), "exp": (None, 120)}.items()}
    return X, Z, cash.reindex(X.index)


def us_long(data: Path):
    u = pd.read_csv(data / "us_monthly.csv", index_col=0, parse_dates=True)
    u = u.dropna(subset=["eq_ret", "bond_ret"])
    lvl = (1 + u["eq_ret"]).cumprod()
    Z = {name: pd.Series(en.causal_z(lvl.values, win, wu), index=u.index)
         for name, (win, wu) in {"r5": (60, 60), "r10": (120, 120), "exp": (None, 120)}.items()}
    return u.rename(columns={"eq_ret": "US", "bond_ret": "UST10"})[["US", "UST10"]], Z


def evaluate(X, Z, cash, setups, weights, start, end, win_years, win_starts, label):
    sub = X.loc[start:end]
    m = sub.index.month.values
    print(f"\n=== {label}: {sub.index[0]:%Y-%m} to {sub.index[-1]:%Y-%m}, {len(sub)} months ===")
    summary = []
    for sname, (e, b) in setups.items():
        for w in weights:
            runs = {}
            for rule in RULES:
                for zn in (Z if rule in Z_RULES else ["-"]):
                    z = Z[zn].loc[start:end].values if zn != "-" else np.full(len(sub), np.nan)
                    r, nreb, tr = sim(sub[e].values, sub[b].values, m, z, w, rule)
                    runs[(rule, zn)] = (pd.Series(r, index=sub.index), nreb, tr)
            base = runs[("annual", "-")][0]
            rows = {}
            for k, (r, nreb, tr) in runs.items():
                s = stats(r, cash)
                s["reb/yr"] = nreb / (len(r) / 12)
                s["turnover/yr %"] = tr / (len(r) / 12) * 100
                s["dCAGR"] = s["CAGR"] - stats(base, cash)["CAGR"]
                if k != ("annual", "-"):
                    s["p(mean)"] = boot_mean_p(r, base)
                    if cash is not None:
                        s["p(Sharpe>)"] = boot_p(r, base, cash)
                rows[k] = s
            # Rolling windows: CAGR difference against annual
            for k in runs:
                diffs = []
                for y0 in win_starts:
                    a, bnd = f"{y0}-01", f"{y0 + win_years - 1}-12"
                    ss = X.loc[a:bnd]
                    if len(ss) < win_years * 12 - 1:
                        continue
                    mm = ss.index.month.values
                    zz = Z[k[1]].loc[a:bnd].values if k[1] != "-" else np.full(len(ss), np.nan)
                    ra, _, _ = sim(ss[e].values, ss[b].values, mm, zz, w, k[0])
                    rb_, _, _ = sim(ss[e].values, ss[b].values, mm, zz, w, "annual")
                    g = lambda x: (np.prod(1 + x) ** (12 / len(x)) - 1) * 100  # noqa: E731
                    diffs.append(g(ra) - g(rb_))
                diffs = np.array(diffs)
                rows[k][f"{win_years}y ahead %"] = (diffs > 0.005).mean() * 100
                rows[k][f"{win_years}y mean d"] = diffs.mean()
                rows[k][f"{win_years}y worst d"] = diffs.min()
            t = pd.DataFrame(rows).T
            t.index.names = ["rule", "Z line"]
            print(f"\n{sname}, {round(w * 100)}/{round(100 - w * 100)}")
            print(t.round(3).to_string())
            t["setup"], t["w"] = sname, w
            summary.append(t.reset_index())
    return pd.concat(summary)


def main() -> None:
    data = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else None
    pd.set_option("display.width", 260)
    pd.set_option("display.max_columns", 30)

    X, Z, cash = world(data)
    wsum = evaluate(X, Z, cash, {"A1 SWDA+VGGS": ("SWDA", "VGGS"), "B2 WDGA+IBTM": ("WDGA", "IBTM")},
                    (0.6, 0.8), "1982-01", "2026-10", 20, range(1982, 2007), "World, GBP")

    U, ZU = us_long(data)
    usum = evaluate(U, ZU, None, {"US stocks + US 10y": ("US", "UST10")}, (0.6, 0.8),
                    "1881-01", "2024-06", 20, range(1881, 2005), "US, USD (Shiller)")

    n_tests = len([r for r in RULES if r in Z_RULES]) * 3
    print(f"\nZ-based variants per setup and weight: {n_tests}. Bonferroni 5% level: p < {0.05 / n_tests:.4f}")
    for name, s in (("World", wsum), ("US long", usum)):
        z = s[s["Z line"] != "-"]
        best = z.sort_values("dCAGR", ascending=False).head(8)
        print(f"\n{name}: top 8 Z variants by full-period CAGR gain against annual")
        cols = [c for c in ["setup", "w", "rule", "Z line", "CAGR", "dCAGR", "maxDD", "reb/yr", "p(mean)", "20y ahead %", "20y mean d", "20y worst d"] if c in best]
        print(best[cols].round(3).to_string(index=False))
        print(f"  share of Z variants with a positive full-period gain: {(z['dCAGR'] > 0).mean() * 100:.0f}% of {len(z)}")
        print(f"  share with p(mean) < 0.05: {(z['p(mean)'] < 0.05).mean() * 100:.0f}%, below Bonferroni: {(z['p(mean)'] < 0.05 / n_tests).mean() * 100:.0f}%")
    if out:
        out.mkdir(parents=True, exist_ok=True)
        wsum.to_csv(out / "z_rebalance_world.csv", index=False)
        usum.to_csv(out / "z_rebalance_us.csv", index=False)


if __name__ == "__main__":
    main()
