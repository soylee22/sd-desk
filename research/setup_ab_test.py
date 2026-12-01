"""Setup A (unhedged stocks + GBP-hedged bonds) against setup B (GBP-hedged stocks + unhedged US Treasuries),
GBP, monthly, 1972 to 2026, with the fees of cheap real ETFs.

Proxies and fees (fees as a yearly drag):
  SWDA  MSCI World in GBP, unhedged ................................. 0.20%
  WDGA  MSCI World, USD part hedged to GBP (USD return + UK-US 3m gap) 0.09%
  VGGS  8-country 10y government bonds, hedged to GBP (sixty_forty.bond_leg, which includes 0.10%)
  IBTG  US 2y par bond, hedged to GBP ............................... 0.10% (not confirmed)
  TSY3  US 2y par bond, unhedged .................................... 0.05%
  IBTM  US 8.5y par bond, unhedged .................................. 0.07% (not confirmed)
US yields from Yahoo (^IRX, ^FVX, ^TNX). Real returns use UK CPI.
The WDGA proxy hedges only the USD part of the index. Real hedged funds hedge every currency.

Usage: python3 research/setup_ab_test.py <data dir>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import boot_p, run, sharpe  # noqa: E402
from igwd_bond_test import yahoo  # noqa: E402


def main() -> None:
    data = Path(sys.argv[1])
    df, cash = sv.build(data)
    idx = df.index
    fx = sv.sf.fred(data, "DEXUSUK").reindex(idx).ffill()
    us3m = sv.sf.fred(data, "IR3TIB01USM156N").reindex(idx).ffill() / 100
    irx, fvx, tnx = (yahoo(data, n).reindex(idx).ffill() for n in ("IRX", "FVX", "TNX"))
    to_gbp = fx.shift(1) / fx
    gap = (cash.shift(1) - us3m.shift(1)) / 12  # monthly hedge carry: UK minus US short rate
    b2 = sv.sf.par_bond_return(irx + (fvx - irx) * 1.75 / 4.75, 2.0).reindex(idx)
    b85 = sv.sf.par_bond_return(fvx + (tnx - fvx) * 3.5 / 5, 8.5).reindex(idx)
    X = pd.DataFrame({
        "SWDA": df["eq"] - 0.0020 / 12,
        "WDGA": (1 + df["eq"]) * (fx / fx.shift(1)) - 1 + gap - 0.0009 / 12,
        "VGGS": df["global10h"],
        "IBTG": b2 + gap - 0.0010 / 12,
        "TSY3": (1 + b2 - 0.0005 / 12) * to_gbp - 1,
        "IBTM": (1 + b85 - 0.0007 / 12) * to_gbp - 1,
    }).dropna()
    cash = cash.reindex(X.index)
    cpi = sv.sf.uk_cpi(data)
    infl = cpi.pct_change().reindex(X.index).fillna(0)
    m = X.index.month.values
    print(f"{X.index[0]:%Y-%m} to {X.index[-1]:%Y-%m}, {len(X)} months")

    designs = {
        "A1 SWDA + VGGS (hedged global govt)": ("SWDA", "VGGS"),
        "A2 SWDA + IBTG (hedged US 1-3y)": ("SWDA", "IBTG"),
        "B1 WDGA + TSY3 (unhedged US 1-3y)": ("WDGA", "TSY3"),
        "B2 WDGA + IBTM (unhedged US 7-10y)": ("WDGA", "IBTM"),
        "both hedged: WDGA + VGGS": ("WDGA", "VGGS"),
        "both unhedged: SWDA + IBTM": ("SWDA", "IBTM"),
    }
    ports = {}
    for w in (0.6, 0.8):
        for name, (e, b) in designs.items():
            ports[f"{round(w*100)}/{round(100-w*100)} {name}"] = pd.Series(run(X[e].values, X[b].values, m, w, "annual"), index=X.index)
    ports["100% SWDA"] = X["SWDA"]
    ports["100% WDGA"] = X["WDGA"]
    rows = {}
    for k, r in ports.items():
        w = (1 + r).cumprod()
        real = (1 + r) / (1 + infl) - 1
        wr = (1 + real).cumprod()
        yr = (1 + r).groupby(r.index.year).prod() - 1
        rows[k] = {"CAGR": (w.iloc[-1] ** (12 / len(r)) - 1) * 100, "real CAGR": (wr.iloc[-1] ** (12 / len(r)) - 1) * 100,
                   "vol": r.std() * np.sqrt(12) * 100, "maxDD": (w / w.cummax() - 1).min() * 100,
                   "real maxDD": (wr / wr.cummax() - 1).min() * 100, "Sharpe": sharpe(r, cash),
                   "worst yr": yr.min() * 100, "2022": ((1 + r.loc["2022"]).prod() - 1) * 100,
                   "1973-74": ((1 + r.loc["1973":"1974"]).prod() - 1) * 100,
                   "2008": ((1 + r.loc["2008"]).prod() - 1) * 100}
    pd.set_option("display.width", 250)
    print(pd.DataFrame(rows).T.round(2).to_string())

    print("\nHead to head at 60/40 (rolling windows, CAGR difference first minus second):")
    pairs = [("A1 SWDA + VGGS (hedged global govt)", "B2 WDGA + IBTM (unhedged US 7-10y)"),
             ("A1 SWDA + VGGS (hedged global govt)", "B1 WDGA + TSY3 (unhedged US 1-3y)"),
             ("A2 SWDA + IBTG (hedged US 1-3y)", "B1 WDGA + TSY3 (unhedged US 1-3y)")]
    for a, b in pairs:
        ra, rb = ports["60/40 " + a], ports["60/40 " + b]
        la, lb = np.log1p(ra), np.log1p(rb)
        out = []
        for yrs in (10, 20):
            d = (np.exp((la.rolling(yrs * 12).sum() - lb.rolling(yrs * 12).sum()) / yrs) - 1).dropna() * 100
            out.append(f"{yrs}y: first ahead {(d > 0).mean()*100:.0f}%, mean {d.mean():+.2f}pp")
        dec = ((1 + ra).groupby((ra.index.year // 10) * 10).prod() ** (12 / ra.groupby((ra.index.year // 10) * 10).size())
               - (1 + rb).groupby((rb.index.year // 10) * 10).prod() ** (12 / rb.groupby((rb.index.year // 10) * 10).size())) * 100
        print(f"  {a[:2]} vs {b[:2]}: {'; '.join(out)}; Sharpe p(first better) {boot_p(ra, rb, cash):.3f}, p(second better) {boot_p(rb, ra, cash):.3f}")
        print("     by decade (pp/yr): " + ", ".join(f"{int(k)}s {v:+.2f}" for k, v in dec.items()))

    # Hedge decomposition for world stocks: hedged minus unhedged = carry minus USD move
    carry = gap.reindex(X.index)
    usd_move = (fx / fx.shift(1) - 1).reindex(X.index)  # + = GBP up, which hurts unhedged holders
    yrs = len(X) / 12
    print("\nWhat hedging the USD part earned, 1972 to 2026 (per year):")
    print(f"  carry (UK minus US 3m rate): {carry.sum() / yrs * 100:+.2f}%")
    print(f"  GBP move against USD: {((fx.iloc[-1] / fx.loc[X.index[0]]) ** (1 / yrs) - 1) * 100:+.2f}% a year (from {fx.loc[X.index[0]]:.2f} to {fx.iloc[-1]:.2f})")
    hv = (1 + X["WDGA"] + 0.0009 / 12).prod() ** (1 / yrs) - 1
    uv = (1 + X["SWDA"] + 0.0020 / 12).prod() ** (1 / yrs) - 1
    print(f"  hedged world {hv*100:.2f}% against unhedged {uv*100:.2f}% before fees: {(hv-uv)*100:+.2f}pp a year")
    for a, b in (("1972", "1989"), ("1990", "2009"), ("2010", "2026")):
        c = carry.loc[a:b].sum() / (len(carry.loc[a:b]) / 12) * 100
        print(f"  {a}-{b}: carry {c:+.2f}% a year")
    print(f"  latest month {X.index[-1]:%Y-%m}: UK 3m {cash.iloc[-1]*100:.2f}%, US 3m {us3m.iloc[-1]*100:.2f}%, carry {(cash.iloc[-1]-us3m.iloc[-1])*100:+.2f}% a year")
    print(f"  volatility: unhedged world {X['SWDA'].std()*np.sqrt(12)*100:.1f}%, hedged {X['WDGA'].std()*np.sqrt(12)*100:.1f}%; "
          f"US 10y bond unhedged {X['IBTM'].std()*np.sqrt(12)*100:.1f}%, hedged 2y {X['IBTG'].std()*np.sqrt(12)*100:.1f}%, "
          f"unhedged 2y {X['TSY3'].std()*np.sqrt(12)*100:.1f}%, USD/GBP {usd_move.std()*np.sqrt(12)*100:.1f}%")


if __name__ == "__main__":
    main()
