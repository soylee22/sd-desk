"""DCA and lump sum grids for SD channel timing rules on one world equity tracker.

Usage: python3 research/grid.py <out_dir>   (reads markets.pkl from diagnostics.py)
"""
from __future__ import annotations

import pickle
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import engine as en



def dca_rules(signal: str) -> list[en.Rule]:
    R = [en.rule_dca()]
    for g in (0.5, 1.0, 1.5, 2.0, 2.5, 3.0):
        for s in (None, -1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0):
            if s is not None and s >= g:
                continue
            R.append(en.rule_gate(g, s, signal=signal))
        R.append(en.rule_gate(g, g - 1e-9, signal=signal))
    for mw in (6, 12, 24):
        R.append(en.rule_gate(1.5, 0.0, maxwait=mw, signal=signal))
    for lo, hi in ((0.0, 2.0), (0.5, 2.5), (1.0, 2.5), (1.0, 3.0), (1.5, 3.0)):
        for s in (None, 0.0, 1.0):
            R.append(en.rule_ramp(lo, hi, s, signal=signal))
    for beta in (0.25, 0.5, 1.0, 2.0):
        for cap in (2.0, 3.0):
            for z0 in (0.0, 0.5, 1.0):
                R.append(en.rule_formula(beta, cap, z0, signal=signal))
    R += switch_rules(signal)
    return R


def switch_rules(signal: str) -> list[en.Rule]:
    R = []
    for go in (1.5, 2.0, 2.5, 3.0):
        for gi in (-0.5, 0.0, 0.5, 1.0, 1.5):
            if gi >= go:
                continue
            for w in (0.0, 0.5):
                R.append(en.rule_tactical(go, gi, w, signal=signal))
    for go in (0.5, 1.0, 1.5, 2.0):
        for gi in (-1.0, 0.0):
            R.append(en.rule_sd_trend(go, gi, signal=signal))
    R += [en.rule_trend_cash(), en.rule_trend_switch(), en.rule_mom_switch()]
    return R


def lump_rules(signal: str) -> list[en.Rule]:
    R = [en.rule_lump_now()]
    for g in (0.0, 0.5, 1.0, 1.5, 2.0, 2.5):
        for s in (-1.0, -0.5, 0.0, 0.5, 1.0, 1.5, 2.0):
            if s >= g:
                continue
            for mw in (None, 12, 24, 36):
                R.append(en.rule_gate(g, s, maxwait=mw, signal=signal))
        for mw in (None, 12, 24):
            R.append(en.rule_gate(g, g - 1e-9, maxwait=mw, signal=signal))
    for n in (3, 6, 12, 24):
        R.append(en.rule_formula(0.0, 1.0, 0.0, signal=signal, n_months=n))
        for beta in (0.5, 1.0, 2.0):
            for z0 in (0.0, 1.0):
                R.append(en.rule_formula(beta, 3.0, z0, signal=signal, n_months=n))
    R += switch_rules(signal)
    return R


def valid_starts(mk: en.Market, signal: str, H: int, lo: str | None = None, hi: str | None = None) -> np.ndarray:
    z = mk.z[signal]
    n = len(z)
    ok = ~np.isnan(z) & ~np.isnan(mk.trend) & ~np.isnan(mk.mom)
    first = int(np.argmax(ok))
    last_ret = int(np.where(~np.isnan(mk.re))[0].max())
    starts = np.arange(first, last_ret - H + 2)
    if lo:
        starts = starts[mk.dates[starts] >= pd.Timestamp(lo)]
    if hi:
        starts = starts[mk.dates[starts] + pd.DateOffset(months=H) <= pd.Timestamp(hi)]
    return starts


def full_period(mk, rules, signal, mode, lo=None, hi=None):
    z = mk.z[signal]
    ok = ~np.isnan(z) & ~np.isnan(mk.trend) & ~np.isnan(mk.mom)
    first = int(np.argmax(ok))
    if lo:
        first = max(first, int(np.searchsorted(mk.dates.values, np.datetime64(pd.Timestamp(lo)))))
    last = int(np.where(~np.isnan(mk.re))[0].max())
    if hi:
        last = min(last, int(np.searchsorted(mk.dates.values, np.datetime64(pd.Timestamp(hi)))) - 1)
    H = last - first + 1
    starts = np.array([first])
    rows = []
    for r in rules:
        m = en.run(r, mk, starts, H, mode)
        irr = en.irr_dca(m["V"], H)[0] if mode == "dca" else m["twr_cagr"][0]
        rows.append({"rule": r.name, "family": r.family, "signal": signal, "V": m["V"][0], "irr": irr,
                     "twr_cagr": m["twr_cagr"][0], "sharpe": m["sharpe"][0], "mdd": m["mdd"][0],
                     "gilt_share": m["gilt_share"][0], "months": H,
                     "from": str(mk.dates[first].date()), "to": str(mk.dates[last].date())})
    df = pd.DataFrame(rows)
    base = df.iloc[0]
    df["V_vs_base"] = df["V"] / base["V"] - 1
    df["irr_vs_base"] = df["irr"] - base["irr"]
    return df


def rolling(mk, rules, signal, mode, H, lo=None, hi=None):
    starts = valid_starts(mk, signal, H, lo, hi)
    base = None
    rows = []
    for r in rules:
        m = en.run(r, mk, starts, H, mode)
        if base is None:
            base = m
        ratio = m["V"] / base["V"]
        cagr = en.irr_dca(m["V"], H) if mode == "dca" else (m["V"] ** (12.0 / H) - 1)
        rows.append({"rule": r.name, "family": r.family, "signal": signal, "H": H, "n_starts": len(starts),
                     "median_ratio": np.median(ratio) - 1, "mean_ratio": ratio.mean() - 1,
                     "win_rate": float((ratio > 1.0 + 1e-9).mean()), "tie_rate": float((np.abs(ratio - 1) <= 1e-9).mean()),
                     "p05_ratio": np.quantile(ratio, 0.05) - 1, "p95_ratio": np.quantile(ratio, 0.95) - 1,
                     "median_cagr": np.median(cagr), "mean_cagr": cagr.mean(), "p05_cagr": np.quantile(cagr, 0.05),
                     "median_sharpe": np.median(m["sharpe"]), "median_mdd": np.median(m["mdd"]),
                     "worst_mdd": m["mdd"].min(), "gilt_share": m["gilt_share"].mean()})
    return pd.DataFrame(rows)


def main() -> None:
    OUT = Path(sys.argv[1])
    W, U = pickle.load(open(OUT / "markets.pkl", "rb"))
    pd.set_option("display.width", 250)
    pd.set_option("display.max_colwidth", 70)
    results = {}
    for mk, sigs in ((W, ("exp", "r10")), (U, ("exp", "r10"))):
        for sig in sigs:
            tag = f"{'world' if mk is W else 'us'}_{sig}"
            rules = dca_rules(sig)
            fp = full_period(mk, rules, sig, "dca")
            r10 = rolling(mk, rules, sig, "dca", 120)
            r20 = rolling(mk, rules, sig, "dca", 240)
            if mk is W:
                h1 = full_period(mk, rules, sig, "dca", hi="2004-01-01")
                h2 = full_period(mk, rules, sig, "dca", lo="2004-01-01")
            else:
                h1 = full_period(mk, rules, sig, "dca", hi="1952-01-01")
                h2 = full_period(mk, rules, sig, "dca", lo="1952-01-01")
            fp.to_csv(OUT / f"dca_full_{tag}.csv", index=False)
            r10.to_csv(OUT / f"dca_roll10_{tag}.csv", index=False)
            r20.to_csv(OUT / f"dca_roll20_{tag}.csv", index=False)
            h1.to_csv(OUT / f"dca_half1_{tag}.csv", index=False)
            h2.to_csv(OUT / f"dca_half2_{tag}.csv", index=False)
            results[tag] = (fp, r10, r20, h1, h2)
            print(f"done DCA {tag}: {len(rules)} rules", flush=True)

            lr = lump_rules(sig)
            for H in (12, 36, 60, 120):
                lp = rolling(mk, lr, sig, "lump", H)
                lp.to_csv(OUT / f"lump_h{H}_{tag}.csv", index=False)
            print(f"done lump {tag}: {len(lr)} rules", flush=True)


if __name__ == "__main__":
    main()
