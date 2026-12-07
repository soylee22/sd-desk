"""Stock/bond mix frontier: return, volatility, Sharpe and max fall for every stock weight 0 to 100%.

Pairs (GBP, monthly, annual rebalance, cheap-ETF fees, proxies as in setup_ab_test.py):
  A1  SWDA (MSCI World, unhedged) + VGGS (8-country 10y govt bonds, hedged to GBP)
  B2  WDGA (MSCI World, USD part hedged) + IBTM (US 8.5y Treasury, unhedged)
  CASH SWDA + UK 3m cash (the capital market line: mixing with the risk-free asset)
Sharpe uses UK 3m cash as the risk-free rate.
Tangency = the stock weight with the highest Sharpe on each line.

Usage: python3 research/frontier_mix.py <data dir> <out.json>
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import run, sharpe  # noqa: E402
from igwd_bond_test import yahoo  # noqa: E402

PERIODS = {"1972-2026": ("1972", "2026"), "2000-2026": ("2000", "2026"), "2010-2026": ("2010", "2026")}


def series(data: Path) -> tuple[pd.DataFrame, pd.Series]:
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
        "CASH": cash / 12,
    }).dropna()
    return X, cash.reindex(X.index)


def stats(r: pd.Series, cash: pd.Series) -> dict:
    w = (1 + r).cumprod()
    return {"cagr": (w.iloc[-1] ** (12 / len(r)) - 1) * 100, "mean": r.mean() * 1200,
            "vol": r.std() * np.sqrt(12) * 100, "dd": (w / w.cummax() - 1).min() * 100,
            "sharpe": sharpe(r, cash)}


def main() -> None:
    X, cash = series(Path(sys.argv[1]))
    pairs = {"A1": ("SWDA", "VGGS"), "B2": ("WDGA", "IBTM"), "CASH": ("SWDA", "CASH")}
    out = {"start": f"{X.index[0]:%Y-%m}", "end": f"{X.index[-1]:%Y-%m}", "periods": {}}
    for pname, (a, b) in PERIODS.items():
        Xp, cp = X.loc[a:b], cash.loc[a:b]
        m = Xp.index.month.values
        res = {"rf": cp.mean() * 100, "months": len(Xp), "from": f"{Xp.index[0]:%Y-%m}", "pairs": {}}
        for k, (e, bd) in pairs.items():
            rows = []
            for w in range(0, 101):
                r = pd.Series(run(Xp[e].values, Xp[bd].values, m, w / 100, "annual"), index=Xp.index)
                rows.append({"w": w, **{s: round(v, 3) for s, v in stats(r, cp).items()}})
            best = max(rows, key=lambda x: x["sharpe"] if x["w"] > 0 else -9)
            res["pairs"][k] = {"rows": rows, "tangency": best["w"]}
            print(f"{pname} {k}: tangency {best['w']}% stocks, Sharpe {best['sharpe']:.2f}, "
                  f"CAGR {best['cagr']:.1f}, vol {best['vol']:.1f} | 60%: Sharpe {rows[60]['sharpe']:.2f} "
                  f"CAGR {rows[60]['cagr']:.1f} | 100%: Sharpe {rows[100]['sharpe']:.2f} CAGR {rows[100]['cagr']:.1f}")
        out["periods"][pname] = res
    Path(sys.argv[2]).write_text(json.dumps(out))


if __name__ == "__main__":
    main()
