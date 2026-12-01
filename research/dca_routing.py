"""Monthly saving into a stock/bond mix: where should each new payment go, and does the SD channel help?

Setups (proxies and fees as setup_ab_test.py): A1 SWDA + VGGS, B2 WDGA + IBTM, at 80/20 (and 60/40, 90/10 for
the plain rule). One payment of 1 each month, starting from zero. Decisions use only data known at the time.

Payment rules (the stock target is fixed unless stated):
  pro-rata        split each payment at the target, rebalance every December
  underweight     put each payment into the asset below its target first, rebalance every December
  bonds first     put each payment into bonds, rebalance every December (dry powder for the rebalance)
  stocks first    put each payment into stocks, rebalance every December
  cash-flow only  underweight rule, never sell (no December rebalance)
  SD route        Z <= 0: all to stocks. Z >= +1: all to bonds. Between: pro-rata. Rebalance every December
  SD route, no sell  the same routing, never sell
  SD tilt         target stock share = 80% - 10 x Z, kept within 60% to 95%, payments to the underweight
                  asset, rebalance every December. Compared with a fixed target at its own average share.
Z: real-time SD channel of the unhedged world index in GBP (log OLS line, engine.causal_z) with three line
windows: rolling 5 years, rolling 10 years and expanding (from 1972, 10-year warm-up).

Outputs: money-weighted annual return (IRR) of the saver, end value per 1 paid in, worst fall of the
time-weighted return, and the average stock share. Full period 1982-01 to 2026-10, plus 20-year windows
that start every January from 1982 to 2006.

Usage: python3 research/dca_routing.py <data dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en  # noqa: E402
import sixty_forty_variants as sv  # noqa: E402
from igwd_bond_test import yahoo  # noqa: E402

COST = 0.0005


def build(data: Path):
    df, cash = sv.build(data)
    idx = df.index
    fx = sv.sf.fred(data, "DEXUSUK").reindex(idx).ffill()
    us3m = sv.sf.fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100
    irx, fvx, tnx = (yahoo(data, n).reindex(idx).ffill() for n in ("IRX", "FVX", "TNX"))
    gap = (cash.shift(1) - us3m.shift(1)) / 12
    b85 = sv.sf.par_bond_return(fvx + (tnx - fvx) * 3.5 / 5, 8.5).reindex(idx)
    X = pd.DataFrame({
        "SWDA": df["eq"] - 0.0020 / 12,
        "WDGA": (1 + df["eq"]) * (fx / fx.shift(1)) - 1 + gap - 0.0009 / 12,
        "VGGS": df["global10h"],
        "IBTM": (1 + b85 - 0.0007 / 12) * (fx.shift(1) / fx) - 1,
    }).dropna()
    lvl = (1 + df["eq"].fillna(0)).cumprod()  # unhedged world level, month ends from 1972
    Z = {name: pd.Series(en.causal_z(lvl.values, w, wu), index=lvl.index).reindex(X.index)
         for name, (w, wu) in {"r5": (60, 60), "r10": (120, 120), "exp": (None, 120)}.items()}
    return X, Z


def simulate(rs, rb, months, z, rule, w=0.8, tilt_target=None):
    """Monthly saver. Returns values (after the payment), payments, time-weighted returns, stock shares."""
    S = B = 0.0
    vals, twr, shares = [], [], []
    prev = None
    for i, (a, b, m) in enumerate(zip(rs, rb, months)):
        S *= 1 + a
        B *= 1 + b
        if prev is not None and prev > 0:
            twr.append((S + B) / prev - 1)
        tgt = w
        if rule == "SD tilt":
            tgt = float(np.clip(0.80 - 0.10 * z[i], 0.60, 0.95)) if not np.isnan(z[i]) else 0.80
        if rule == "fixed matched":
            tgt = tilt_target
        c = 1.0
        if rule == "pro-rata":
            S += c * tgt; B += c * (1 - tgt)
        elif rule == "bonds first":
            B += c
        elif rule == "stocks first":
            S += c
        elif rule in ("underweight", "cash-flow only", "SD tilt", "fixed matched"):
            tot = S + B + c
            need_s = max(0.0, tgt * tot - S)
            put_s = min(c, need_s)
            S += put_s; B += c - put_s
        elif rule in ("SD route", "SD route, no sell"):
            zi = z[i]
            if np.isnan(zi) or 0 < zi < 1:
                S += c * tgt; B += c * (1 - tgt)
            elif zi <= 0:
                S += c
            else:
                B += c
        sell = rule not in ("cash-flow only", "SD route, no sell")
        if sell and m == 12 and S + B > 0:
            tot = S + B
            tr = abs(S - tgt * tot)
            tot -= COST * 2 * tr
            S, B = tgt * tot, (1 - tgt) * tot
        vals.append(S + B)
        shares.append(S / (S + B))
        prev = S + B
    return np.array(vals), np.array(twr), np.array(shares)


def irr_monthly(vals):
    """IRR for a payment of 1 at the start of each month and the final value at the end."""
    n = len(vals)
    lo, hi = -0.5, 0.5
    for _ in range(100):
        r = (lo + hi) / 2
        fv = np.sum((1 + r) ** np.arange(n, 0, -1))  # each payment compounded to the end (payments at month start)
        lo, hi = (r, hi) if fv < vals[-1] else (lo, r)
    return (1 + r) ** 12 - 1


def summary(vals, twr, shares):
    w = np.cumprod(1 + twr)
    return {"IRR": irr_monthly(vals) * 100, "end per 1 paid": vals[-1] / len(vals),
            "maxDD": (w / np.maximum.accumulate(w) - 1).min() * 100, "avg stocks": shares.mean() * 100}


def main() -> None:
    data = Path(sys.argv[1])
    X, Z = build(data)
    pd.set_option("display.width", 250)
    rules = ["pro-rata", "underweight", "bonds first", "stocks first", "cash-flow only", "SD route", "SD route, no sell", "SD tilt"]
    setups = {"A1 SWDA+VGGS": ("SWDA", "VGGS"), "B2 WDGA+IBTM": ("WDGA", "IBTM")}

    def window_runs(a, b):
        sub = X.loc[a:b]
        m = sub.index.month.values
        res = {}
        for sname, (e, bd) in setups.items():
            for zn in ("r5", "r10", "exp"):
                z = Z[zn].loc[a:b].values
                for rule in rules:
                    if rule.startswith("SD") or zn == "r5":
                        key = (sname, rule if rule.startswith("SD") else rule, zn if rule.startswith("SD") else "-")
                        v, t, sh = simulate(sub[e].values, sub[bd].values, m, z, rule)
                        res[key] = summary(v, t, sh)
                        if rule == "SD tilt":
                            v2, t2, sh2 = simulate(sub[e].values, sub[bd].values, m, z, "fixed matched", tilt_target=round(sh.mean(), 2))
                            res[(sname, "fixed at SD tilt's avg share", zn)] = summary(v2, t2, sh2)
        return res

    full = window_runs("1982-01", "2026-10")
    t = pd.DataFrame(full).T
    t.index.names = ["setup", "rule", "Z line"]
    print("Monthly saving, 1982-01 to 2026-10, 80/20 target:")
    print(t.round(2).to_string())

    # Plain pro-rata across stock weights and setups
    rows = []
    for sname, (e, bd) in {**setups, "B1-like WDGA+VGGS": ("WDGA", "VGGS")}.items():
        for w in (0.6, 0.8, 0.9, 1.0):
            sub = X.loc["1982-01":]
            v, tw, sh = simulate(sub[e].values, sub[bd].values, sub.index.month.values, np.full(len(sub), np.nan), "pro-rata", w=w)
            rows.append({"setup": sname, "stocks": int(w * 100), **summary(v, tw, sh)})
    print("\nPro-rata saving by stock weight, 1982-01 to 2026-10:")
    print(pd.DataFrame(rows).round(2).to_string(index=False))

    # Rolling 20-year windows: each rule against pro-rata, same setup
    recs = []
    for y0 in range(1982, 2007):
        res = window_runs(f"{y0}-01", f"{y0 + 19}-12")
        for (s, rule, zn), v in res.items():
            base = res[(s, "pro-rata", "-")]["IRR"]
            recs.append({"setup": s, "rule": rule, "Z line": zn, "start": y0, "dIRR": v["IRR"] - base, "maxDD": v["maxDD"]})
    r = pd.DataFrame(recs)
    g = r.groupby(["setup", "rule", "Z line"]).agg(mean_dIRR=("dIRR", "mean"), ahead_pct=("dIRR", lambda s: (s > 0.001).mean() * 100),
                                                  worst=("dIRR", "min"), best=("dIRR", "max"), maxDD=("maxDD", "mean"))
    print("\n20-year windows starting 1982 to 2006 (25 windows): IRR difference against pro-rata, pp a year")
    print(g.round(3).to_string())
    tilt = r[r.rule.isin(["SD tilt", "fixed at SD tilt's avg share"])].pivot_table(index=["setup", "Z line", "start"], columns="rule", values="dIRR")
    tilt["tilt minus matched"] = tilt["SD tilt"] - tilt["fixed at SD tilt's avg share"]
    print("\nSD tilt against a fixed target at its own average share (20-year windows):")
    print(tilt.groupby(level=[0, 1])["tilt minus matched"].agg(["mean", lambda s: (s > 0).mean() * 100, "min", "max"]).round(3).to_string())


if __name__ == "__main__":
    main()
