"""Block score and bootstrap test for the 1972 to 2026 synthetic 60/40 designs.

Same method as etf_grid_score.py, on 19 separate 3-year blocks (the last one is 2026 alone) instead of 6.
Designs: two stock options x six bond options (sixty_forty_variants.build) x four rebalance rules, at a fixed stock weight.
Stock options: 'world' (MSCI World in GBP, unhedged) and 'world hedged' (the USD part hedged to GBP:
USD return plus the UK minus US 3m rate gap). The hedge covers only USD, so it understates the hedge
when non-US markets were large (Japan near 40% of MSCI World in 1989).

Usage: python3 research/sixty_forty_score.py <data_dir> [weight]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import sixty_forty_variants as sv  # noqa: E402
from etf_grid_score import RULES, boot_p, run, sharpe  # noqa: E402

BASE = ("world", "global10h", "annual")


def main() -> None:
    data = Path(sys.argv[1])
    w = float(sys.argv[2]) if len(sys.argv) > 2 else 0.6
    df, cash = sv.build(data)
    fx = sv.sf.fred(data, "DEXUSUK").reindex(df.index).ffill()
    us_s = sv.sf.fred(data, "IR3TIB01USM156N").reindex(df.index).ffill() / 100
    eqs = {"world": df["eq"],
           "world hedged": (1 + df["eq"]) * (fx / fx.shift(1)) - 1 + (cash.shift(1) - us_s.shift(1)) / 12}
    eqs["world hedged"] = eqs["world hedged"].fillna(df["eq"])
    m = df.index.month.values
    bonds = [b for b in df.columns if b != "eq"]
    series = {(e, b, rule): pd.Series(run(er.values, df[b].values, m, w, rule), index=df.index)
              for e, er in eqs.items() for b in bonds for rule in RULES}
    for e, er in eqs.items():
        series[(e, "100% stocks", "-")] = er

    years = list(range(1972, 2027, 3))
    blocks = [(str(y), str(min(y + 2, 2026))) for y in years]
    sh = pd.DataFrame({f"{a}-{b[2:]}": {k: sharpe(r.loc[a:b], cash) for k, r in series.items()} for a, b in blocks})
    pct = sh.rank(axis=0, pct=True) * 100
    sc = pd.DataFrame({"score": pct.mean(axis=1), "worst_blk": pct.min(axis=1),
                       "top_half_%": (pct > 50).mean(axis=1) * 100})
    sc["CAGR"] = [((1 + r).prod() ** (12 / len(r)) - 1) * 100 for r in series.values()]
    sc["Sharpe"] = [sharpe(r, cash) for r in series.values()]
    sc["maxDD"] = [((1 + r).cumprod() / (1 + r).cumprod().cummax() - 1).min() * 100 for r in series.values()]
    sc = sc.sort_values("score", ascending=False)
    sc.to_csv(data / f"score72_w{int(w * 100)}.csv")
    print(f"{df.index[0]:%Y-%m} to {df.index[-1]:%Y-%m}, stock weight {w:.0%}, {len(blocks)} blocks, {len(series)} designs")
    t = sc.copy()
    t.index = [" | ".join(k) for k in t.index]
    print(t.round(2).to_string())

    h = len(blocks) // 2
    s1, s2 = pct.iloc[:, :h].mean(axis=1), pct.iloc[:, h:].mean(axis=1)
    print(f"\nPersistence: rank corr of {blocks[0][0]}-{blocks[h-1][1]} score vs {blocks[h][0]}-{blocks[-1][1]} score = "
          f"{s1.corr(s2, method='spearman'):+.2f}")

    base = series[BASE]
    print(f"\nBootstrap vs {' | '.join(BASE)} (12-month blocks, 4000 draws), Bonferroni over {len(series) - 1} designs:")
    rows = []
    for k in sc.index:
        if k == BASE:
            continue
        r = series[k]
        p_up = boot_p(r, base, cash)
        rows.append({"design": " | ".join(k), "dSharpe": sharpe(r, cash) - sharpe(base, cash),
                     "dCAGR_pp": (((1 + r).prod() / (1 + base).prod()) ** (12 / len(r)) - 1) * 100,
                     "p_better": p_up, "p_worse": boot_p(base, r, cash)})
    t = pd.DataFrame(rows)
    t["p_worse_bonf"] = (t["p_worse"] * len(rows)).clip(upper=1)
    print(t.round(3).to_string(index=False))


if __name__ == "__main__":
    main()
